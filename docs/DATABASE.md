# Database design

Nuage Libre stores its data in **PostgreSQL 18** (container `nuage-postgres`,
image `pgvector/pgvector:pg18`). This document follows the classic design steps:
business rules → conceptual model (MCD) → logical model (MLD) → physical model
(MPD / SQL), then covers access rights, migrations and verification.

## 1. Business rules

| # | Rule |
|---|---|
| R1 | A conversation has a title, a model name, a creation date and a last-update date. |
| R2 | A conversation contains zero or more messages. |
| R3 | A message belongs to exactly one conversation. |
| R4 | A message is written either by the user or by the assistant (nothing else). |
| R5 | An assistant message may store the model's reasoning and generation statistics. |
| R6 | Deleting a conversation deletes all its messages. |
| R7 | A question and its answer are always saved together (never one without the other). |
| R8 | Each answer records the model that produced it; a conversation can mix several models and remembers the latest one. |
| R9 | A user has a unique username (lower case, 3 to 50 characters) and a display name. Until v0.6 a single user, the "Ghost User", owned all the data; since v0.6 the initial administrator took over that very account. |
| R10 | A conversation belongs to exactly one user; a user owns zero or more conversations. Deleting a user deletes their conversations (and their messages). |
| R11 | A file belongs to exactly one user; a user owns zero or more files. |
| R12 | A user who still owns files cannot be deleted (their bytes on disk must be removed first). |
| R13 | A file has a display name, a type, a size (≥ 0) and a storage location *relative* to the storage folder; two files never share a location. |
| R14 | A file is either only stored in the cloud, or also indexed in the AI memory (`is_vectorized`); uploading only stores it. |
| R15 | A folder belongs to exactly one user and has a non-empty name; a user owns zero or more folders. Deleting a user deletes their folders. |
| R16 | A folder is either at the root of the cloud or inside exactly one parent folder **of the same user**; it contains zero or more folders and zero or more files. |
| R17 | Two folders in the same place (same parent, or both at the root) never share a name. |
| R18 | A file is either at the root or in exactly one folder **of the same user**. A folder that still contains files, directly or in a sub-folder, cannot be deleted; deleting an empty folder deletes its (empty) sub-folders. |
| R19 | A folder is never its own parent, and folders are nested at most 32 levels deep. |
| R20 | A user signs in with a password, of which only an Argon2id hash is kept; an account with a *locked* password (`!`) cannot sign in. |
| R21 | A user has exactly one role: `admin` (can also manage the accounts) or `user`. A new account is a `user` unless stated otherwise. |
| R22 | A user is active or deactivated; a deactivated user cannot sign in, and their sessions end at once. Their data is kept. |
| R23 | Changing a user's password or deactivating them ends every session opened before (session version). |
| R24 | At least one active administrator always exists (an administrator cannot deactivate or demote themselves). |

## 2. Conceptual data model (MCD, Merise)

```
┌────────────────┐                ┌────────────────────┐                ┌────────────────────┐
│      USER      │      OWNS      │   CONVERSATION     │    CONTAINS    │      MESSAGE       │
├────────────────┤ 0,n ───── 1,1  ├────────────────────┤ 0,n ───── 1,1  ├────────────────────┤
│ id             │                │ id                 │                │ id                 │
│ username       │                │ title              │                │ role               │
│ display_name   │                │ model              │                │ content            │
│ password_hash  │                │ created_at         │                │ thinking           │
│ role           │                │ updated_at         │                │ model              │
│ is_active      │                └────────────────────┘                │ token_count        │
│ token_version  │                                                      │ generation_ms      │
│ created_at     │                                                      │ created_at         │
└────────────────┘                                                      └────────────────────┘
   0,n │   │ 0,n
       │   └────── ORGANISES ─────────────┐
STORES │                               1,1 │
   1,1 │                                   │
┌────────────────┐                ┌────────────────────┐
│      FILE      │     IS IN      │      FOLDER        │ 0,1
├────────────────┤ 0,1 ───── 0,n  ├────────────────────┤──┐ IS INSIDE
│ id             │                │ id                 │  │ (reflexive)
│ filename       │                │ name               │  │
│ file_path      │                │ created_at         │──┘ 0,n
│ mime_type      │                └────────────────────┘
│ size           │
│ is_vectorized  │
│ created_at     │
└────────────────┘
```

Cardinalities: a user *owns* 0..n conversations, *stores* 0..n files and
*organises* 0..n folders (R10, R11, R15); each of them belongs to exactly 1
user. In the usual "one-to-many" vocabulary these are **1,N** relationships
(`users 1 ──< N conversations`, `users 1 ──< N files`): Merise writes the
minimum too, 0,n on the user's side because a new account owns nothing yet,
and 1,1 on the other side because a conversation or a file always has exactly
one owner (R10, R11). Since v0.6 the USER entity also carries the
authentication attributes (R20 to R23); `role` is a property of the user,
not a separate entity, because it takes one of two fixed values (R21). A conversation *contains* 0..n messages (R2); a message is *contained
in* exactly 1 conversation (R3). A file *is in* 0..1 folder (0 = at the
root) and a folder holds 0..n files (R18). The reflexive association *is
inside* links a folder to 0..1 parent and 0..n children (R16): the tree.
The rule "same user" across these associations (R16, R18) is an
*inter-association constraint* that Merise notes beside the diagram; the
physical model enforces it with composite foreign keys.

## 3. Logical data model (MLD)

Each 1,1 – 0,n association becomes a foreign key on the "1,1" side:

- **users** (<u>id</u>, username, display_name, password_hash, role, is_active, token_version, created_at)
- **conversations** (<u>id</u>, #user_id, title, model, created_at, updated_at)
- **messages** (<u>id</u>, #conversation_id, role, content, thinking, model, token_count, generation_ms, created_at)
- **files** (<u>id</u>, #user_id, #folder_id, filename, file_path, mime_type, size, is_vectorized, created_at)
- **folders** (<u>id</u>, #user_id, #parent_id, name, created_at)

The reflexive association becomes a foreign key of `folders` to itself
(`parent_id`). For R16 and R18, `(parent_id, user_id)` and
`(folder_id, user_id)` reference the pair `folders (id, user_id)`.

```mermaid
erDiagram
    users ||--o{ conversations : owns
    users ||--o{ files : stores
    users ||--o{ folders : organises
    folders |o--o{ folders : "is inside"
    folders |o--o{ files : "is in"
    conversations ||--o{ messages : contains
    users {
        uuid id PK
        varchar(50) username "UNIQUE, CHECK lower-case format"
        varchar(100) display_name
        varchar(255) password_hash "Argon2id PHC string, or ! = locked"
        varchar(16) role "CHECK admin|user, DEFAULT user"
        boolean is_active "DEFAULT true"
        int token_version "DEFAULT 0"
        timestamptz created_at
    }
    conversations {
        uuid id PK
        uuid user_id FK "ON DELETE CASCADE"
        varchar(200) title
        varchar(255) model
        timestamptz created_at
        timestamptz updated_at
    }
    folders {
        uuid id PK
        uuid user_id FK "ON DELETE CASCADE"
        uuid parent_id FK "nullable = root, (parent_id, user_id), CASCADE"
        varchar(255) name "UNIQUE NULLS NOT DISTINCT per parent"
        timestamptz created_at
    }
    files {
        uuid id PK
        uuid user_id FK "ON DELETE RESTRICT"
        uuid folder_id FK "nullable = root, (folder_id, user_id), RESTRICT"
        varchar(255) filename
        varchar(255) file_path "UNIQUE, relative"
        varchar(255) mime_type
        bigint size "CHECK >= 0"
        boolean is_vectorized "DEFAULT false"
        timestamptz created_at
    }
    messages {
        uuid id PK
        uuid conversation_id FK
        varchar(16) role "CHECK user|assistant"
        text content
        text thinking "nullable"
        varchar(255) model "nullable, assistant only"
        int token_count "nullable"
        int generation_ms "nullable"
        timestamptz created_at
    }
```

## 4. Physical data model (MPD)

SQL generated from the Alembic migrations with `alembic upgrade head --sql`
(the migration files in `migrations/versions/` are the source of truth). Final
schema after the six migrations:

```sql
CREATE TABLE users (
    id             UUID                     DEFAULT gen_random_uuid() NOT NULL,
    username       VARCHAR(50)              NOT NULL,
    created_at     TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    display_name   VARCHAR(100)             NOT NULL,              -- v0.6
    password_hash  VARCHAR(255)             NOT NULL,              -- v0.6, Argon2id
    role           VARCHAR(16)              DEFAULT 'user' NOT NULL,  -- v0.6
    is_active      BOOLEAN                  DEFAULT true NOT NULL,    -- v0.6
    token_version  INTEGER                  DEFAULT 0 NOT NULL,       -- v0.6
    PRIMARY KEY (id),
    CONSTRAINT uq_users_username UNIQUE (username),
    CONSTRAINT ck_users_role CHECK (role IN ('admin', 'user')),
    CONSTRAINT ck_users_username_format CHECK (username ~ '^[a-z0-9][a-z0-9._-]{2,49}$'),
    CONSTRAINT ck_users_display_name_not_empty CHECK (display_name <> ''),
    CONSTRAINT ck_users_password_hash_not_empty CHECK (password_hash <> '')
);
-- Seeded by migration c3e9a1d4b7f2: the Ghost User (see app/modules/users/current_user.py), locked
-- and made administrator by a1f4c2e9b7d3, then claimed at startup by the
-- initial administrator of .env (same id: it keeps all the existing data).
INSERT INTO users (id, username) VALUES ('a644871e-8417-4565-91f6-0813f368ff3c', 'ghost');

CREATE TABLE conversations (
    id          UUID                     DEFAULT gen_random_uuid() NOT NULL,
    title       VARCHAR(200)             NOT NULL,
    model       VARCHAR(255)             NOT NULL,
    created_at  TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    updated_at  TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    user_id     UUID                     NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT fk_conversations_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE INDEX ix_conversations_user_id_updated_at ON conversations (user_id, updated_at);

CREATE TABLE messages (
    id               UUID                     DEFAULT gen_random_uuid() NOT NULL,
    conversation_id  UUID                     NOT NULL,
    role             VARCHAR(16)              NOT NULL,
    content          TEXT                     NOT NULL,
    thinking         TEXT,
    model            VARCHAR(255),
    token_count      INTEGER,
    generation_ms    INTEGER,
    created_at       TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_messages_role CHECK (role IN ('user', 'assistant')),
    FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
);
CREATE INDEX ix_messages_conversation_id_created_at ON messages (conversation_id, created_at);

CREATE TABLE folders (
    id          UUID                     DEFAULT gen_random_uuid() NOT NULL,
    user_id     UUID                     NOT NULL,
    parent_id   UUID,                                       -- NULL = at the root
    name        VARCHAR(255)             NOT NULL,
    created_at  TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_folders_name_not_empty CHECK (name <> ''),
    CONSTRAINT ck_folders_not_own_parent CHECK (parent_id <> id),
    CONSTRAINT fk_folders_parent_id_folders FOREIGN KEY (parent_id, user_id) REFERENCES folders (id, user_id) ON DELETE CASCADE,
    CONSTRAINT fk_folders_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT uq_folders_id_user_id UNIQUE (id, user_id),
    CONSTRAINT uq_folders_user_id_parent_id_name UNIQUE NULLS NOT DISTINCT (user_id, parent_id, name)
);

CREATE TABLE files (
    id             UUID                     DEFAULT gen_random_uuid() NOT NULL,
    user_id        UUID                     NOT NULL,
    folder_id      UUID,                                    -- NULL = at the root
    filename       VARCHAR(255)             NOT NULL,
    file_path      VARCHAR(255)             NOT NULL,
    mime_type      VARCHAR(255)             NOT NULL,
    size           BIGINT                   NOT NULL,
    is_vectorized  BOOLEAN                  DEFAULT false NOT NULL,
    created_at     TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT fk_files_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT uq_files_file_path UNIQUE (file_path),
    CONSTRAINT ck_files_path_relative CHECK (left(file_path, 1) <> '/' AND strpos(file_path, '..') = 0),
    CONSTRAINT ck_files_size_not_negative CHECK (size >= 0),
    CONSTRAINT ck_files_filename_not_empty CHECK (filename <> ''),
    CONSTRAINT fk_files_folder_id_folders FOREIGN KEY (folder_id, user_id) REFERENCES folders (id, user_id) ON DELETE RESTRICT
);
CREATE INDEX ix_files_user_id_folder_id_created_at ON files (user_id, folder_id, created_at);
```

### Type and constraint choices

| Choice | Reason |
|---|---|
| `UUID` primary keys, `gen_random_uuid()` | Not guessable when exposed in URLs (built into PostgreSQL ≥ 13) |
| `TIMESTAMP WITH TIME ZONE` | Stored in UTC; displayed correctly whatever the device's time zone |
| `VARCHAR(200)` title | Bounded: titles are generated (≤ 60 chars) but the column protects against abuse |
| `TEXT` content / thinking | Answers can be very long; PostgreSQL `TEXT` has no performance penalty vs `VARCHAR` |
| `CHECK (role IN …)` | Enforces R4 in the database itself, whatever the client |
| `FOREIGN KEY … ON DELETE CASCADE` | Enforces R3 (no orphan message) and R6 |
| Index `(user_id, updated_at)` | The sidebar query `WHERE user_id = ? ORDER BY updated_at DESC LIMIT 50` reads the index instead of sorting the table; `user_id` first also serves the FK check when a user is deleted (PostgreSQL does not index foreign keys by itself) |
| Index `(conversation_id, created_at)` | "Messages of one conversation in order" is answered directly by the index |
| `user_id NOT NULL` **without default** | "Fail closed": a row whose owner was forgotten is refused (R10, R11), never silently given to the Ghost User |
| `conversations.user_id` `ON DELETE CASCADE` | Enforces R10 (right to erasure: conversations and, by the existing cascade, messages) |
| `files.user_id` `ON DELETE RESTRICT` | Enforces R12: a row describes bytes on disk that PostgreSQL cannot delete; a cascade would lose track of them |
| `UNIQUE (username)` | Enforces R9. The constraint is backed by a B-tree index, which also answers the login query `WHERE username = ?`: no extra index needed |
| `CHECK (username ~ '^[a-z0-9][a-z0-9._-]{2,49}$')` | Usernames are stored in lower case only, so `Killian` and `killian` can never be two accounts; same rule as `app/modules/users/policy.py` |
| `password_hash VARCHAR(255)`, never the password | R20. Argon2id PHC string (~97 characters): algorithm, parameters and salt travel with the hash, so the parameters can be raised later. `!` = locked account (as in `/etc/shadow`), matched by no password |
| `role VARCHAR(16)` + `CHECK (role IN ('admin', 'user'))`, `DEFAULT 'user'` | R21 in the database itself; least privilege by default. A `CHECK` rather than a PostgreSQL `ENUM` type: adding a role later is one `ALTER TABLE … CONSTRAINT`, an `ENUM` cannot drop values. A separate `roles` table would be over-design for two fixed values |
| `is_active BOOLEAN DEFAULT true` | R22: deactivation instead of deletion (reversible, the data is kept; deleting must first remove the bytes on disk, R12) |
| `token_version INTEGER DEFAULT 0` | R23: each session token carries the value it was issued with; incrementing it revokes all older tokens at once (a JWT cannot be "deleted") |
| `users.id` unchanged by authentication | The tables holding the data (`conversations`, `files`, `folders`) did not change at all in v0.6: they already referenced `users (id)` |
| `files.file_path` relative + `UNIQUE` + `CHECK` (no leading `/`, no `..`) | Enforces R13; a row can never designate a file outside the storage folder (path traversal defence in the database itself) |
| `BIGINT size` | A 32-bit `INTEGER` overflows at 2 GiB, the default upload limit |
| `is_vectorized BOOLEAN DEFAULT false` | Enforces R14 |
| Index `(user_id, folder_id, created_at)` on `files` | "Files of user X in folder Y, newest first" answered by the index; `user_id` first also serves the FK checks (user or folder deleted). Replaced `(user_id, created_at)` in v0.5.1 |
| `folders`: adjacency list (`parent_id`) | Simplest tree to keep consistent: one row per folder, a move is one `UPDATE`; the path of a folder is one recursive query (`WITH RECURSIVE`, bounded). Alternatives compared in `docs/CLOUD_STORAGE.md` §11.2 |
| Composite FKs `(parent_id, user_id)` and `(folder_id, user_id)` → `folders (id, user_id)` + `UNIQUE (id, user_id)` | Enforce R16 and R18 in the database: a folder or a file can only be placed in a folder of its own owner, whatever the application does |
| `UNIQUE NULLS NOT DISTINCT (user_id, parent_id, name)` | Enforces R17 at the root too: with a plain `UNIQUE`, two NULL `parent_id` are "different" and duplicates at the root would pass (PostgreSQL ≥ 15). Its index also answers "sub-folders of X, by name" |
| `files.folder_id` `ON DELETE RESTRICT`, `folders.parent_id` `ON DELETE CASCADE` | Enforce R18: deleting a folder takes its empty sub-folders, but never forgets files whose bytes are on disk |
| `folders.user_id` `ON DELETE CASCADE` | Enforces R15: folders are metadata only, like conversations |
| `CHECK (parent_id <> id)` | Part of R19; the depth limit (32) is checked by the service, and the recursive query is bounded |

R7 (question + answer saved together) is enforced by the application with a
single transaction, see `docs/ARCHITECTURE.md` §4.3. The consistency between a
`files` row and its bytes on disk is enforced by the order of operations (disk
first, row last, compensating delete), see `docs/CLOUD_STORAGE.md` §5.2.

## 5. Roles and access rights (least privilege)

Created by `db/init/01-create-roles.sh` the first time the container starts.

| Role | Used by | Rights |
|---|---|---|
| `postgres` | Container administration only | Superuser |
| `nuage_owner` | Alembic migrations | Owns `nuage_libre` and `nuage_libre_test`; can CREATE / ALTER / DROP tables |
| `nuage_app` | The running FastAPI application | `CONNECT`; `SELECT, INSERT, UPDATE, DELETE` on tables. **Cannot** create, alter or drop anything |

- `REVOKE ALL ON DATABASE … FROM PUBLIC`: no other role can even connect.
- `REVOKE CREATE ON SCHEMA public FROM PUBLIC`: the app cannot create objects.
- `ALTER DEFAULT PRIVILEGES FOR ROLE nuage_owner …`: every table created later by
  a migration automatically grants the DML rights to `nuage_app`.

Resulting privileges (`\dp`), `arwd` = INSERT (a), SELECT (r), UPDATE (w), DELETE (d).
The two tables added in v0.5 received exactly the same rights automatically,
thanks to the default privileges (verified on the real database on 2026-11-12):

```
 conversations | nuage_owner=arwdDxtm/nuage_owner  nuage_app=arwd/nuage_owner
 files         | nuage_owner=arwdDxtm/nuage_owner  nuage_app=arwd/nuage_owner
 messages      | nuage_owner=arwdDxtm/nuage_owner  nuage_app=arwd/nuage_owner
 users         | nuage_owner=arwdDxtm/nuage_owner  nuage_app=arwd/nuage_owner
```

### Verification (performed on 2026-11-09)

Connected as `nuage_app`:

```
nuage_libre=> INSERT INTO conversations(title, model) VALUES ('t','m') RETURNING id;
 96c63e70-c1fb-4968-8ca0-108b1c294767                       -- allowed ✅

nuage_libre=> DROP TABLE messages;
ERROR:  must be owner of table messages                     -- refused ✅

nuage_libre=> CREATE TABLE pirate(x int);
ERROR:  permission denied for schema public                 -- refused ✅

nuage_libre=> INSERT INTO messages(conversation_id, role, content)
              VALUES (gen_random_uuid(), 'hacker', 'x');
ERROR:  new row for relation "messages" violates check constraint "ck_messages_role"  ✅
```

### Verification of the v0.5 tables (performed on 2026-11-12, test database)

Connected as `nuage_app`:

```
DROP TABLE files;
ERROR:  must be owner of table files                                          ✅
ALTER TABLE users ADD COLUMN is_admin boolean;
ERROR:  must be owner of table users                                          ✅
INSERT INTO files (user_id, filename, file_path, mime_type, size)
       VALUES ('a644871e-…', 'x', '/etc/shadow', 'text/plain', 1);
ERROR:  new row for relation "files" violates check constraint "ck_files_path_relative"  ✅
INSERT INTO files (…, file_path, …) VALUES (…, 'a/../../etc/shadow', …);
ERROR:  new row for relation "files" violates check constraint "ck_files_path_relative"  ✅
INSERT INTO conversations (title, model) VALUES ('t', 'm');
ERROR:  null value in column "user_id" of relation "conversations" violates not-null constraint  ✅
```

### Verification of the v0.5.1 table (performed on 2026-11-12, test database)

Connected as `nuage_app` (the default privileges of `db/init/` granted the
four DML rights on the new table automatically, nothing else):

```
privileges of nuage_app on folders: SELECT, INSERT, UPDATE, DELETE           ✅
DROP TABLE folders;
ERROR:  must be owner of table folders                                        ✅
ALTER TABLE folders DROP CONSTRAINT uq_folders_user_id_parent_id_name;
ERROR:  must be owner of table folders                                        ✅
INSERT INTO folders (user_id, name) VALUES ('a644871e-…', '');
ERROR:  new row for relation "folders" violates check constraint "ck_folders_name_not_empty"  ✅
```

The composite foreign keys, `NULLS NOT DISTINCT`, `RESTRICT` / `CASCADE` and
the bounded recursion are verified by the automated tests, which connect as
`nuage_app` too (T-SEC-11, T-SEC-12, T-FOLD-14 to T-FOLD-17).

### Verification of the v0.6 columns (performed on 2026-11-13, test database)

Connected as `nuage_app`, which keeps exactly its four DML rights on `users`:

```
privileges of nuage_app on users: DELETE, INSERT, SELECT, UPDATE              ✅
ALTER TABLE users DROP CONSTRAINT ck_users_role;
ERROR:  must be owner of table users                                          ✅
UPDATE users SET role = 'superadmin' WHERE username = 'killian';
ERROR:  new row for relation "users" violates check constraint "ck_users_role"  ✅
INSERT INTO users (username, display_name, password_hash) VALUES ('Admin', 'X', 'h');
ERROR:  new row for relation "users" violates check constraint "ck_users_username_format"  ✅
INSERT INTO users (username, password_hash) VALUES ('eve', 'h');
ERROR:  null value in column "display_name" of relation "users" violates not-null constraint  ✅
INSERT INTO users (username, display_name, password_hash) VALUES ('eve', 'Eve', '');
ERROR:  new row for relation "users" violates check constraint "ck_users_password_hash_not_empty"  ✅
```

Note: the application role can still `UPDATE users SET role = 'admin'` (it
needs `UPDATE` to change passwords). Who may do it is decided by the
application (`require_admin`); a compromise of the application process
itself is outside what database rights can prevent.

### Network exposure

The container publishes port 5432 on `127.0.0.1` only (`compose.yaml`): the
database is reachable by the application on the same machine, but not from the
local network nor from Tailscale peers.

## 6. Migrations (Alembic)

The schema is versioned like code. Each change is a Python file in
`migrations/versions/` with an `upgrade()` and a `downgrade()` function; Alembic
records the applied version in the `alembic_version` table.

```bash
uv run alembic upgrade head                   # apply all pending migrations
uv run alembic downgrade -1                   # revert the last one
uv run alembic history                        # list migrations
uv run alembic upgrade head --sql             # print the SQL without running it
# After editing a module's models.py (app/modules/*/models.py, each one is
# imported by migrations/env.py; a NEW module must be added there):
uv run alembic revision --autogenerate -m "add users table"
uv run alembic check                          # do the models match the database? (no file written)
```

### Migration history

| Revision | Date | Change | Type |
|---|---|---|---|
| `f7179d8256ea` | 2026-11-09 | Create `conversations` and `messages` | Schema |
| `902d09722b60` | 2026-11-09 | Add `messages.model` + backfill existing answers from `conversations.model` | Schema + **data** migration |
| `c3e9a1d4b7f2` | 2026-11-12 | Create `users` + seed the Ghost User; add `conversations.user_id` (nullable → backfill → NOT NULL → FK); replace the `updated_at` index by `(user_id, updated_at)` | Schema + **data** migration |
| `d8f2b6e1a5c4` | 2026-11-12 | Create `files` (FK RESTRICT, UNIQUE path, CHECK constraints, index) | Schema |
| `6bb4819d7897` | 2026-11-12 | Create `folders` (composite FKs, `UNIQUE NULLS NOT DISTINCT`, CHECKs); add `files.folder_id` (nullable: existing files stay at the root, no backfill) + composite FK; replace the `files` index by `(user_id, folder_id, created_at)` | Schema (v0.5.1) |
| `a1f4c2e9b7d3` | 2026-11-13 | Authentication: add `users.display_name`, `password_hash`, `role`, `is_active`, `token_version` (nullable → backfill → NOT NULL); existing accounts locked (`!`), Ghost User → `admin`; 4 `CHECK` constraints | Schema + **data** migration (v0.6) |

The second migration shows the two kinds of migration: `ADD COLUMN` changes the
structure, and an `UPDATE … FROM` join fills the new column for rows that already
existed, so no old answer is left without a model. Applied to the real database on
2026-11-09:

```
 role      | model is null | count
-----------+---------------+-------
 assistant | f             |     7     -- every existing answer got its model
 user      | t             |     7     -- user messages: NULL by design
```

The migration was also tested for reversibility (`alembic downgrade -1` then
`alembic upgrade head`).

**`c3e9a1d4b7f2`: why the autogenerated script had to be rewritten.**
`alembic revision --autogenerate` produced
`add_column('conversations', Column('user_id', nullable=False))`. That runs on
an empty test database but **fails on the real one**: PostgreSQL cannot add a
NOT NULL column to a table that already has rows (they would have no value).
The script was rewritten with the standard three steps: add the column as
nullable, backfill it (every existing conversation → Ghost User), then set
NOT NULL and add the foreign key; all in one transaction. It also seeds the
Ghost User with `op.bulk_insert` (parameterised), and freezes its UUID as a
literal instead of importing it from the application (a migration must replay
identically forever; test T-USER-01 checks both values are still equal).

Tested before touching real data: a "legacy" conversation was inserted in the
test database, the migration applied, and the conversation was found owned by
the Ghost User. Then applied to the real database on 2026-11-12, after a
`pg_dump` backup:

```
 username | conversations          conversations_without_owner      messages
----------+---------------         ----------------------------     --------
 ghost    |            13                                     0           38
```

Reversibility of both v0.5 migrations: `alembic downgrade -2` (only
`conversations` and `messages` remain, as in v0.4), then `alembic upgrade head`,
then `alembic check` → "No new upgrade operations detected" (models and
migrations in sync).

**`6bb4819d7897` (folders, v0.5.1).** Autogenerated, then reviewed: the
statements were reordered (the new index is created before the old one is
dropped) and commented; nothing else needed changing, because the new column
is nullable and NULL already means "at the root" for every existing file.
Tested for reversibility (`downgrade` to `d8f2b6e1a5c4`, `upgrade head`,
`alembic check`: no drift) and by a mutation (the migration without
`NULLS NOT DISTINCT` makes T-FOLD-17 and T-FOLD-18 fail).

**`a1f4c2e9b7d3` (authentication, v0.6): rewritten by hand, like
`c3e9a1d4b7f2`.** Autogenerate produced `add_column(..., nullable=False)` for
`display_name` and `password_hash` (fails on the real database, which holds
the Ghost User) and no `CHECK` constraint at all (autogenerate does not detect
them). The script uses the three safe steps again: nullable columns, backfill
(display name = username, password locked with `!`, Ghost User → `admin`),
then `NOT NULL` and the constraints, in one transaction.

Tested before touching real data, on the test database: a second "legacy"
account and a conversation were inserted, the migration applied (both accounts
locked, Ghost User `admin`, the other `user`, the conversation untouched), the
`CHECK` constraints refused `superadmin`, `Killian` and a missing display
name, then `downgrade -1`, `upgrade head` and `alembic check` (no drift).
Applied to the real database on 2026-11-13 after a `pg_dump` backup; the
application's startup then **claimed** the Ghost User for the administrator of
`.env` (same id, nothing moved):

```
 before (migration only)                     after the first startup of v0.6
 username | role  | conv | files | folders   username | role  | conv | files | folders
----------+-------+------+-------+--------   ---------+-------+------+-------+--------
 ghost    | admin |   18 |    68 |      11   killian  | admin |   18 |    68 |      11
```

Signed in as `killian`, the API listed the 18 conversations and the summary
of the 68 files (22.9 MB) and 11 folders; anonymous requests got 401.

Migrations run with the `nuage_owner` role (`NUAGE_MIGRATION_DATABASE_URL`);
PostgreSQL's transactional DDL means a failing migration is fully rolled back.

## 7. Backup and restore

```bash
# Backup (custom compressed format)
podman exec nuage-postgres pg_dump -U postgres -Fc nuage_libre > backup_$(date +%F).dump
# Restore into an empty database
podman exec -i nuage-postgres pg_restore -U postgres -d nuage_libre --clean < backup_2026-11-09.dump
```

Data itself lives in the named volume `nuage-pgdata`, which survives container
re-creation and image upgrades.

The files of the private cloud are **not** in the database: back up the storage
folder too (`NUAGE_STORAGE_DIR`), right after the dump, see
`docs/CLOUD_STORAGE.md` §9.

## 8. Next evolutions

- **v0.6 – authentication** ✅ (2026-11-13): `display_name`, `password_hash`
  (Argon2id), `role`, `is_active`, `token_version` added to `users`;
  `conversations`, `files` and `folders` did not change, as planned by the
  Ghost User strategy (`docs/CLOUD_STORAGE.md` §2.3). Possible next steps:
  `last_login_at` (spot dormant accounts), account deletion (bytes on disk
  first, then the row), per-user quotas.
- **v0.9 – RAG**: `document_chunks (id, file_id → files.id ON DELETE CASCADE,
  chunk_index, content, embedding VECTOR(768))` with an HNSW index for similarity
  search (pgvector); `files.is_vectorized` set to true once a file is indexed.
