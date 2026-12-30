import { useSyncExternalStore } from "react";
import { createClient } from "@supabase/supabase-js";

const url = import.meta.env.VITE_SUPABASE_URL;
const key =
  import.meta.env.VITE_SUPABASE_ANON_KEY ||
  import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY;

// Inspect only the callback type before the SDK consumes the fragment. A URL
// hint can block the chat, but only a Supabase session can enable a reset.
function callbackScreen() {
  const params = new URLSearchParams(window.location.hash.slice(1));
  new URLSearchParams(window.location.search).forEach((v, k) => params.set(k, v));
  if (params.get("type") === "recovery") {
    return params.get("access_token") ? "checking" : "invalid";
  }
  if (params.has("error") || params.has("error_code") || params.has("error_description")) {
    return /otp|expired|email link|recovery/i.test(
      [params.get("error_code"), params.get("error_description")].join(" "),
    ) ? "invalid" : "sign-in-error";
  }
  return null;
}

const callback = callbackScreen();
export const supabase = url && key ? createClient(url, key) : null;
const recoveryKey = `lexrag-recovery:${url}`;
const listeners = new Set();
let state = { ready: false, user: null, screen: callback, notice: "" };

function publish(changes) {
  state = { ...state, ...changes };
  listeners.forEach((notify) => notify());
}

// Persist only the user ID as a routing hint across refreshes. The SDK owns
// session storage, verification and token refresh.
function rememberRecovery(id) {
  try {
    if (id) localStorage.setItem(recoveryKey, id);
    else localStorage.removeItem(recoveryKey);
  } catch {
    // Storage may be disabled. The current page still handles recovery.
  }
}

function isRecovering(user) {
  try {
    return user && localStorage.getItem(recoveryKey) === user.id;
  } catch {
    return false;
  }
}

function handleAuthEvent(event, session) {
  // A delayed initial snapshot must not replace a newer auth event.
  if (event === "INITIAL_SESSION" && state.ready) return;
  const user = session?.user ?? null;
  let { screen, notice } = state;
  if (event === "PASSWORD_RECOVERY") {
    screen = user ? "reset" : "invalid";
    rememberRecovery(user?.id);
  } else if (event === "SIGNED_OUT") {
    rememberRecovery(null);
    if (screen === "reset") {
      // Another tab may have completed the update, or this session expired.
      screen = null;
      notice = "Your recovery session ended. Log in or use Forgot Password to request another link.";
    } else if (screen === "updated") {
      screen = null;
      notice = "Password reset successfully. Log in with your new password.";
    }
  } else if (user) {
    if (screen !== "updated") notice = "";
    if (state.user && user.id !== state.user.id && ["reset", "updated"].includes(screen)) {
      screen = "invalid";
    } else if (!screen && isRecovering(user)) {
      screen = "reset";
    }
  } else if (event === "INITIAL_SESSION" && !screen) {
    rememberRecovery(null);
  }
  publish({ ready: true, user, screen, notice });
}

// Subscribe synchronously, before React mounts. In the implicit flow,
// INITIAL_SESSION can precede PASSWORD_RECOVERY by a browser task.
if (supabase) {
  const { data: { subscription } } = supabase.auth.onAuthStateChange(handleAuthEvent);
  if (callback) {
    supabase.auth.initialize().then(({ error }) => {
      // Failed callbacks can leave credentials or error details in the URL.
      window.history.replaceState(window.history.state, "", window.location.pathname);
      if (error && state.screen === "checking") {
        publish({ screen: error.name === "AuthRetryableFetchError" ? "offline" : "invalid" });
      }
    });
  }
  import.meta.hot?.dispose(() => {
    subscription.unsubscribe();
    void supabase.auth.dispose();
  });
}

function subscribe(notify) {
  listeners.add(notify);
  return () => listeners.delete(notify);
}

export function useAuth() {
  return useSyncExternalStore(subscribe, () => state);
}

export function dismissLinkError() {
  publish({ screen: isRecovering(state.user) ? "reset" : null });
}

export async function finishRecovery(userId) {
  if (state.user?.id !== userId) return;
  publish({ screen: "updated", notice: "" });
  // SIGNED_OUT returns this browser to login. Keep a retry screen if the
  // session couldn't be cleared, without submitting the password twice.
  try {
    const { error } = await supabase.auth.signOut({ scope: "local" });
    if (error) throw error;
  } catch {
    if (state.user?.id === userId) {
      publish({ notice: "Could not sign out. Check your connection and try again." });
    } else if (!state.user) {
      publish({ notice: "Password reset. Signed out here, but server sign-out could not be confirmed." });
    }
  }
}
