"""Read-only WSL check of the recovered installation. Only print aggregates."""
import backup
from production_data import source, sql


def main():
    pg, url = source()

    def rows(db, query):
        return sql(pg, query, "lexrag_" + db).decode().splitlines()

    def expect(label, db, query, value):
        result = rows(db, query)
        print(label, result)
        if result != [value]:
            raise SystemExit("Unexpected " + label)

    expect("sections, distinct IDs, Acts, categories, blanks", "corpus",
           "SELECT count(*),count(distinct section_id),count(distinct act),"
           "count(distinct category_id),count(*) filter(where coalesce(trim(section_content),'')='') from sections",
           "7958|7958|42|10|0")
    expect("TOCs and unique IDs", "corpus", "SELECT count(*),count(distinct section_id) from tocs", "7958|7958")
    expect("unmatched sections/TOCs", "corpus",
           "SELECT count(*) from sections full join tocs using(section_id,act,section_number)"
           " where sections.section_id is null or tocs.section_id is null", "0")
    expect("corpus revision", "corpus", "select version_num from alembic_version", "2539aa6f3e85")
    expect("users revision", "users", "select version_num from alembic_version", "11b859dbcfe6")
    expect("orphan or wrong owner messages", "users",
           "select count(*) from chat_messages m left join chat_sessions s using(session_id,user_id)"
           " where s.session_id is null", "0")
    sessions = set(rows("users", "select session_id from chat_sessions"))
    threads = set(rows("main", "select distinct thread_id from checkpoints"))
    print("sessions, threads, threads without sessions, sessions without checkpoints",
          len(sessions), len(threads), len(threads - sessions), len(sessions - threads))
    print("profiles, messages", rows("users", "select (select count(*) from users_meta),count(*) from chat_messages"))
    print("checkpoints, migrations", rows("main", "select count(*),(select count(*) from checkpoint_migrations) from checkpoints"))
    counts = backup.collections(url)
    print(counts)
    for name, expected in (("legal_docs_full_v1", 10932), ("legal_acts_full_v1", 42)):
        info = backup.request(url + "/collections/" + name)
        params = info["config"]["params"]
        dense = params["vectors"]["dense"]
        if (counts[name], info["status"], dense["size"], dense["distance"],
                params["sparse_vectors"]["bm25"]["modifier"]) != (expected, "green", 384, "Cosine", "idf"):
            raise SystemExit("Unexpected index configuration " + name)
    if threads - sessions:
        raise SystemExit("Orphan checkpoints")


if __name__ == "__main__":
    main()
