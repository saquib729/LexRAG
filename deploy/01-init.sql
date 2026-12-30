\set ON_ERROR_STOP on
\getenv owner_password OWNER_PASSWORD
\getenv app_password APP_PASSWORD
CREATE ROLE lexrag_owner LOGIN PASSWORD :'owner_password';
CREATE ROLE lexrag_app LOGIN PASSWORD :'app_password';

CREATE DATABASE lexrag_main OWNER lexrag_owner;
CREATE DATABASE lexrag_corpus OWNER lexrag_owner;
CREATE DATABASE lexrag_users OWNER lexrag_owner;
REVOKE ALL ON DATABASE lexrag_main, lexrag_corpus, lexrag_users FROM PUBLIC;
GRANT CONNECT ON DATABASE lexrag_main, lexrag_corpus, lexrag_users TO lexrag_app;
REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC;
