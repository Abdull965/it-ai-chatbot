-- Where the help pages live once loaded. Safe to run again: nothing is recreated if it already exists.
-- The "vector" extension is created when the database itself is set up (it needs an administrator).

create table if not exists documents (
    id          bigint generated always as identity primary key,
    source      text not null,              -- which collection the page came from, e.g. "gnome-help"
    url         text not null unique,       -- shown to the student as the source of an answer
    title       text not null,
    licence     text not null,              -- the terms the page is reused under
    fetched_at  timestamptz not null default now()
);

create table if not exists passages (
    id           bigint generated always as identity primary key,
    document_id  bigint not null references documents (id) on delete cascade,
    position     integer not null,          -- order within the page
    text         text not null,
    embedding    vector(1024) not null,     -- must match chat.embedding.DIMENSIONS
    unique (document_id, position)
);

-- Makes "find the nearest passages" fast. Cosine distance: 0 means the same meaning, larger means less alike.
create index if not exists passages_embedding_idx on passages using hnsw (embedding vector_cosine_ops);
