-- What each database login may do. Run as the administrator by 07-chat-service.ps1, in one
-- transaction, after the tables exist and before the service starts. Safe to run again: for the three
-- tables it first takes everything away and then gives back exactly what is listed, so a right removed
-- from this file is removed from the database. Being one transaction, a running service never sees the
-- moment in between, and a failure half way leaves the rights as they were.
--
-- The logins themselves are made by the operator (database\cluster.yaml).

revoke all on documents, passages, tickets from chat_web, ticket_staff;

-- The public chat service. It answers from the help pages and files a ticket when it cannot.
--
-- It can add a ticket but cannot read one back, change one or delete one. So someone who took over
-- the web service could not collect the addresses and conversations in the tickets ALREADY STORED.
-- They would still see each new ticket as it passes through the service on its way here; a database
-- cannot prevent that.
--
-- It may fill in only the six fields a student's ticket has. It cannot set the date, or add a ticket
-- already marked closed, either of which would hide it from the limit on open tickets and from the
-- 90-day clean-up. The one column it may read is closed_at, to count open tickets before adding another.
grant select on documents, passages to chat_web;
grant insert (reference, category, problem_summary, steps_tried, contact_email, conversation) on tickets to chat_web;
grant select (closed_at) on tickets to chat_web;

-- The staff tool and the nightly job that deletes tickets over 90 days old. Tickets only, and of a
-- ticket's fields it may change only the three that closing one changes.
grant select, delete on tickets to ticket_staff;
grant update (closed_at, contact_email, conversation) on tickets to ticket_staff;

-- The nightly dump. It may read the chatbot's three tables, and the counters behind their id columns,
-- which a dump records. That includes the tickets with their addresses: a backup that left them out
-- would not be a backup. It has no right to change anything. A table added later must be added here,
-- or the dump will fail on it, loudly, which is the right way round.
revoke all on documents, passages, tickets from backup_reader;
revoke all on all sequences in schema public from backup_reader;
grant select on documents, passages, tickets to backup_reader;
grant select on all sequences in schema public to backup_reader;

-- What every login gets by default and none of these needs.
revoke temporary on database chatbot from public;                       -- temporary tables
revoke connect on database postgres, template1 from public;             -- the server's other databases
-- The database's own copies follow each other as "streaming_replica", and a copy that has just stopped
-- being the main one signs in to the "postgres" database on the new main copy before it rejoins.
-- Without this line the revoke above locks it out and it never comes back (found 2026-12-01, when a
-- storage interruption caused a takeover and the old main copy sat at "waiting for the new primary").
grant connect on database postgres to streaming_replica;
revoke execute on function lo_creat(integer), lo_create(oid), lo_from_bytea(oid, bytea) from public;   -- storing files in the database

-- A statement from the service or the staff tool that runs for half a minute has gone wrong, and a
-- dump that runs for half an hour likewise. The service sets a shorter limit of its own. These are a
-- net for mistakes, not a wall: any login may change this setting for itself.
alter role chat_web set statement_timeout = '30s';
alter role ticket_staff set statement_timeout = '30s';
alter role backup_reader set statement_timeout = '30min';

-- Not preventable here: PostgreSQL lets every login change its own password. A service that had been
-- taken over could change chat_web's and so lock the other copies out at their next restart. The
-- operator does not notice by itself. To put it right, see "Database logins" in infra\README.md.
