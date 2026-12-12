-- Odisha Forest Fire Platform: PostgreSQL 15+ / PostGIS 3
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TYPE user_role AS ENUM ('community','responder','officer','verifier','admin');
CREATE TYPE obs_source AS ENUM ('satellite','community','field');
CREATE TYPE incident_state AS ENUM ('unverified','probable','confirmed','responding',
  'contained','closure_pending','closed','false_positive','reignited');

CREATE TABLE districts (
  id    serial PRIMARY KEY,
  name  text UNIQUE NOT NULL,
  state text NOT NULL DEFAULT 'Odisha',
  geom  geometry(MultiPolygon, 4326)          -- load from Odisha GeoJSON (lng,lat order)
);

CREATE TABLE users (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name          text NOT NULL,
  phone         text UNIQUE,
  role          user_role NOT NULL,
  password_hash text NOT NULL,                -- argon2, never plain text
  created_at    timestamptz NOT NULL DEFAULT now()
);

-- who receives SMS / alerts for each district
CREATE TABLE district_officers (
  district_id int  REFERENCES districts(id),
  user_id     uuid REFERENCES users(id),
  PRIMARY KEY (district_id, user_id)
);

CREATE TABLE incidents (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  state          incident_state NOT NULL DEFAULT 'unverified',
  centroid       geometry(Point, 4326) NOT NULL,
  confidence     numeric(4,3) NOT NULL DEFAULT 0 CHECK (confidence BETWEEN 0 AND 1),
  conflict       boolean NOT NULL DEFAULT false,
  contained_by   uuid REFERENCES users(id),
  reignition_of  uuid REFERENCES incidents(id),
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX incidents_geom_idx  ON incidents USING gist (centroid);
CREATE INDEX incidents_state_idx ON incidents (state);

-- id is generated on the phone, so syncing twice cannot create a duplicate
CREATE TABLE observations (
  id             uuid PRIMARY KEY,
  incident_id    uuid REFERENCES incidents(id),
  source         obs_source NOT NULL,
  channel        text NOT NULL CHECK (channel IN ('firms','simulator','app','sms')),
  geom           geometry(Point, 4326) NOT NULL,
  -- coordinate sanity: must fall inside Odisha's bounding box
  CHECK (ST_X(geom) BETWEEN 81.3 AND 87.6 AND ST_Y(geom) BETWEEN 17.7 AND 22.7),
  accuracy_m     real,
  event_time     timestamptz NOT NULL,        -- when it happened
  received_time  timestamptz NOT NULL DEFAULT now(),  -- when server got it
  reliability    real NOT NULL DEFAULT 1.0 CHECK (reliability BETWEEN 0 AND 1),
  field_confirmed boolean NOT NULL DEFAULT false,
  claims_out     boolean NOT NULL DEFAULT false,
  reporter_id    uuid REFERENCES users(id),
  street         text,
  district_id    int REFERENCES districts(id),
  photo_path     text,
  photo_pending  boolean NOT NULL DEFAULT false,  -- true when report came by SMS, photo still on phone
  raw_sms        text
);
CREATE INDEX obs_geom_idx ON observations USING gist (geom);
CREATE INDEX obs_time_idx ON observations (event_time);

CREATE TABLE assignments (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  incident_id uuid NOT NULL REFERENCES incidents(id),
  team_id     text NOT NULL,
  role        text NOT NULL CHECK (role IN ('lead','support')),
  assigned_by uuid NOT NULL REFERENCES users(id),
  assigned_at timestamptz NOT NULL DEFAULT now(),
  released_at timestamptz
);
-- DB-level guarantee: only ONE active lead team per incident
CREATE UNIQUE INDEX one_active_lead
  ON assignments (incident_id) WHERE role = 'lead' AND released_at IS NULL;

CREATE TABLE closure_verifications (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  incident_id uuid NOT NULL REFERENCES incidents(id),
  declared_by uuid NOT NULL REFERENCES users(id),
  verified_by uuid NOT NULL REFERENCES users(id),
  CHECK (declared_by <> verified_by),         -- independent confirmation
  method      text NOT NULL,                  -- e.g. 'site_visit', 'no_thermal_7d'
  notes       text,
  created_at  timestamptz NOT NULL DEFAULT now()
);

-- append-only, hash-chained audit log
CREATE TABLE event_log (
  seq           bigserial PRIMARY KEY,
  incident_id   uuid,
  kind          text NOT NULL,
  actor_id      text NOT NULL,
  payload       jsonb NOT NULL DEFAULT '{}',
  event_time    timestamptz NOT NULL,
  received_time timestamptz NOT NULL DEFAULT now(),
  prev_hash     text NOT NULL,
  hash          text NOT NULL
);
CREATE FUNCTION forbid_log_change() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'event_log is append-only'; END; $$ LANGUAGE plpgsql;
CREATE TRIGGER event_log_immutable BEFORE UPDATE OR DELETE ON event_log
  FOR EACH ROW EXECUTE FUNCTION forbid_log_change();

CREATE TABLE recovery_plots (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  incident_id   uuid NOT NULL REFERENCES incidents(id),
  geom          geometry(Polygon, 4326),
  baseline_ndvi numeric(4,3),
  burn_severity text
);

CREATE TABLE recovery_checkins (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  plot_id        uuid NOT NULL REFERENCES recovery_plots(id),
  due_day        int  NOT NULL CHECK (due_day IN (30, 90, 180)),
  ndvi           numeric(4,3),
  spring_flowing boolean,
  notes          text,
  photo_path     text,
  reporter_id    uuid REFERENCES users(id),
  created_at     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (plot_id, due_day)
);

-- every inbound SMS is kept, parsed or not (audit + dedupe)
CREATE TABLE sms_inbox (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  from_number    text NOT NULL,
  body           text NOT NULL,
  parsed_ok      boolean NOT NULL,
  observation_id uuid REFERENCES observations(id),
  received_at    timestamptz NOT NULL DEFAULT now()
);