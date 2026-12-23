-- Users, the logs they added, the review queue and the reviews.
-- Deleting a user deletes every row of theirs.

CREATE TABLE users (
    id          bigserial PRIMARY KEY,
    email       text UNIQUE,
    tenhou_name text,
    created     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE games (
    user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    game_id text NOT NULL,
    log     bytea NOT NULL,
    added   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, game_id)
);

-- seat -1 is the user's own seat, found by their name; 0 to 3 is an opponent's
CREATE TABLE jobs (
    id       bigserial PRIMARY KEY,
    user_id  bigint NOT NULL,
    game_id  text NOT NULL,
    seat     int NOT NULL CHECK (seat BETWEEN -1 AND 3),
    player   text NOT NULL,
    priority int NOT NULL,  -- lower runs first
    status   text NOT NULL DEFAULT 'queued'
             CHECK (status IN ('queued', 'running', 'done', 'failed', 'skipped')),
    attempts int NOT NULL DEFAULT 0,
    worker   text,
    beat     timestamptz,   -- the running worker's last sign of life
    reason   text,
    added    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, game_id, seat),
    FOREIGN KEY (user_id, game_id) REFERENCES games ON DELETE CASCADE
);

CREATE INDEX jobs_waiting ON jobs (priority, id) WHERE status IN ('queued', 'running');

CREATE TABLE reviews (
    user_id bigint NOT NULL,
    game_id text NOT NULL,
    seat    int NOT NULL,
    review  jsonb NOT NULL,
    done    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, game_id, seat),
    FOREIGN KEY (user_id, game_id) REFERENCES games ON DELETE CASCADE
);
