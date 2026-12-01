-- Hand-over tickets. Safe to run again: nothing is recreated if it already exists.

create table if not exists tickets (
    id               bigint generated always as identity primary key,
    reference        text not null unique,           -- what the student quotes, e.g. IT-7K3F-Q9XD
    created_at       timestamptz not null default now(),
    closed_at        timestamptz,                    -- null while the ticket is open
    category         text not null,
    problem_summary  text not null,                  -- checked to hold no personal details before it gets here
    steps_tried      jsonb not null,
    contact_email    text,                           -- the only personal detail, typed by the student for this
    conversation     jsonb,                          -- only if the student agreed to include it

    -- The retention rule, enforced by the database itself and not only by our code:
    -- an open ticket has an address to reply to; a closed one keeps no address and no conversation.
    constraint open_ticket_has_contact check (closed_at is not null or contact_email is not null),
    constraint closed_ticket_keeps_nothing_personal check (closed_at is null or (contact_email is null and conversation is null))
);

create index if not exists tickets_open_idx on tickets (created_at) where closed_at is null;

-- The limit on open tickets, held by the database as well as by the service's own request
-- (MAX_OPEN_TICKETS in store.py, which must not be larger than this). The service checks first and
-- gives the student a clear message. This is for a service that has been taken over and no longer
-- asks: its database login can add tickets, and without this could add them without end.
create or replace function refuse_tickets_beyond_the_limit() returns trigger language plpgsql as $$
begin
    if (select count(*) from tickets where closed_at is null) >= 2000 then
        raise exception 'there are already 2000 open tickets';
    end if;
    return new;
end
$$;

create or replace trigger tickets_open_limit before insert on tickets
    for each row execute function refuse_tickets_beyond_the_limit();
