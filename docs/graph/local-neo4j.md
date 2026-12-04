# Local Neo4j

Use Docker Compose v2 with support for `up --wait`. The graph profile runs Neo4j 5.26.34 Community, a patch of the [5.26 LTS line](https://neo4j.com/release-notes/database/) evaluated in [issue #9](https://github.com/marcelusfernandes/civilization/issues/9). The application still uses its current Zep configuration. Its usual Docker command starts the application only, with ports 3000 and 5001 and uploads in `backend/uploads`.

The optional [private Graphiti runtime](private-runtime.md) uses a separate Compose profile.

## Start and connect

1. Create `.neo4j-password` beside `docker-compose.yml`. Paste a generated password into the file as a single ASCII line with no trailing carriage return. Use at least eight printable non-space characters without slashes. Keep this Git-ignored file private and save the password in your password manager. The username is `neo4j`.
2. Run `docker compose up -d --wait neo4j`. This targets the graph service directly and works from a clean checkout without an application `.env`. To start the application and graph service together, configure the application's `.env` as usual and run `docker compose --profile graph up --build -d --wait`.
3. Check `docker compose ps neo4j` for `healthy`. The probe runs an authenticated Cypher query against the default `neo4j` database over Bolt.

| Client | Address with default ports |
| --- | --- |
| Neo4j Browser on the Docker host | `http://127.0.0.1:7474` |
| Bolt client on the Docker host | `bolt://127.0.0.1:7687` |
| Bolt client on the same Compose network | `bolt://neo4j:7687` |

Use the corresponding Bolt address if the Browser prompts for a connection. To use a terminal, run `docker compose exec neo4j cypher-shell -a bolt://127.0.0.1:7687 -u neo4j -d neo4j` and enter the password at the prompt. Run `RETURN 1;` to verify the connection. If a host port is taken, set `NEO4J_HTTP_PORT` or `NEO4J_BOLT_PORT` in your shell or `.env` and use the updated host port. Compose-network addresses always use the container port.

## Stop and recover

- Stop the database with `docker compose stop neo4j`. Start it again with `docker compose up -d --wait neo4j`. The Compose project stores graph data and account state in its `neo4j_data` named volume. Keep the same Compose project name when restarting or recreating the container.
- If startup or readiness fails, check `docker compose ps -a neo4j` and `docker compose logs --tail 100 neo4j`. Resolve any reported port conflict and repeat the start command. For an authentication failure, confirm the username and restore the password that belongs to the existing database in `.neo4j-password`. Neo4j initializes the password from this file only for a fresh volume.
- After editing or restoring the password file, run `docker compose up -d --force-recreate --wait neo4j` to remount it while retaining the volume. If the stored password is lost, follow the [Neo4j password recovery procedure](https://neo4j.com/docs/operations-manual/current/authentication-authorization/password-and-user-recovery/) against the existing volume. Use `docker compose --profile graph down` to stop and remove both services while retaining the named volume. Omit the volume-removal flag.
