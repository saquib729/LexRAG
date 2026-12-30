# LexRAG database backup and recovery

## Make another backup

From Ubuntu in WSL, with Docker and the two LexRAG databases running, use Python 3.11 or newer. Run the command from the project root.

~~~bash
python3 backend/scripts/backup.py
~~~

Before starting, confirm the recovered volume names with the [startup checks](local-development.md#existing-recovered-installation). The script removes only the temporary Qdrant snapshot and test resources it creates. Wait for **Verified backup**. The script makes a new dated folder in `LexRAG Backups` beside the project. It checks a complete PostgreSQL base backup and a full, single-node Qdrant snapshot by starting temporary copies. The temporary volumes are removed after testing. Folders ending in `.partial` have not passed all checks. Avoid indexing or editing chats during backup as the two services are captured separately.

From within the complete dated folder, run the following in Ubuntu and expect five OK results. Keep a trusted copy of the checksum list separately.

~~~bash
sha256sum -c SHA256SUMS
~~~

## What to keep

Copy the **entire dated backup folder** and the **application directory** to a second, private device. The working directory includes the hidden `.env`, the base Compose file and development override, the model cache, code and original corpus files. Keep the same `.env` because the PostgreSQL backup preserves database credentials. The database backup includes chat history and PostgreSQL password hashes. These files are not encrypted by this script. Use encrypted storage and keep them out of public repositories. Hosted Supabase accounts and Gemini services remain external.

## Check or restore on another computer

Use Ubuntu in WSL with Python 3.11+, Docker Engine in Ubuntu, and Docker Compose. Use the same Linux CPU architecture as the original computer (amd64). Docker may download the exact PostgreSQL and Qdrant images by digest. Run only scripts and backups from a trusted source.

1. Put the project and the dated backup on the new computer. Open an Ubuntu terminal **in the dated backup folder** that contains `restore.py`.
2. Run the check below. It uses temporary volumes and can also run on the original computer.

~~~bash
python3 restore.py --check
~~~

3. On the **new Docker installation** only, restore the databases before starting the app. The restore refuses to overwrite either existing volume. If the check fails, stop and keep your original data.

~~~bash
python3 restore.py --restore
~~~

4. From the same terminal, save the backup path, then go to the copied project folder. Enter the path to the restored project when prompted. Keep all three Compose files in this command to use the original database images.

~~~bash
backup_dir="$PWD"
read -rp "Path to the restored project directory: " project_dir
cd -- "$project_dir" || exit 1
docker compose -f docker-compose.yaml -f docker-compose.override.yaml -f "$backup_dir/images.yaml" up --build
~~~

5. Keep the terminal open. Check [the backend](http://localhost:9000/health), then open [LexRAG](http://localhost:5173). Sign in with the same Supabase account and check a saved chat and a new search. Keep the original computer and backup until this works.

The destination volumes are `lexrag_e_recovered_postgres` and `lexrag_e_recovered_qdrant`. If those names already exist, leave them in place. Use a separate Docker installation for recovery.

For details, see the [PostgreSQL base backup documentation](https://www.postgresql.org/docs/17/app-pgbasebackup.html) and [Qdrant storage snapshots](https://qdrant.tech/documentation/snapshots/).
