CREATE TABLE tuning_cards (
    code text PRIMARY KEY,
    fixture_code text NOT NULL REFERENCES wall_fixtures(code),
    lot_code text NOT NULL REFERENCES shade_lots(code),
    lot_version int NOT NULL CHECK (lot_version > 0),
    family_code text NOT NULL REFERENCES shade_families(code),
    status text NOT NULL DEFAULT 'issued' CHECK (status IN ('issued', 'retired')),
    trials_covered int NOT NULL CHECK (trials_covered >= 0),
    gaps_covered int NOT NULL CHECK (gaps_covered >= 0),
    rectangles jsonb NOT NULL,
    grid jsonb NOT NULL,
    training_digest text NOT NULL CHECK (length(training_digest) = 64),
    issued_by text NOT NULL REFERENCES users(username),
    issued_at timestamptz NOT NULL DEFAULT now(),
    retired_at timestamptz
);

CREATE TABLE trial_installations (
    code text PRIMARY KEY,
    card_code text NOT NULL REFERENCES tuning_cards(code),
    fixture_code text NOT NULL REFERENCES wall_fixtures(code),
    scope_code text NOT NULL REFERENCES exhibit_scopes(code),
    gap_mm float NOT NULL CHECK (gap_mm BETWEEN 3 AND 60),
    source_flux float NOT NULL CHECK (source_flux BETWEEN 80 AND 900),
    measured_visibility float NOT NULL CHECK (measured_visibility BETWEEN 0 AND 1),
    minimum_lux float NOT NULL CHECK (minimum_lux >= 0),
    outcome text NOT NULL CHECK (outcome IN ('pass', 'fail')),
    recorded_at timestamptz NOT NULL,
    synced_at timestamptz NOT NULL DEFAULT now(),
    synced_by text NOT NULL REFERENCES users(username)
);

ALTER TABLE installed_shade_proofs ADD COLUMN trial_code text REFERENCES trial_installations(code);
CREATE INDEX tuning_cards_family_status ON tuning_cards(family_code) WHERE status = 'issued';
CREATE INDEX trial_installations_card ON trial_installations(card_code);
