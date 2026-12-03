-- Rôle lecture seule utilisé exclusivement par postgres_exporter.
-- Le mot de passe est transmis au script via une variable psql, jamais committé.
SELECT format('CREATE ROLE pme_exporter LOGIN PASSWORD %L', :'exporter_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pme_exporter')
\gexec

ALTER ROLE pme_exporter WITH LOGIN PASSWORD :'exporter_password';
GRANT pg_monitor TO pme_exporter;
