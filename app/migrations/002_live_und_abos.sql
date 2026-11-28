-- Optional: legt der Bot beim Start selbst an (init_db → create_all). Nur zur Doku / für Handarbeit.
-- mysql -u football_bot -p football_bot < app/migrations/002_live_und_abos.sql

-- OpenLigaDB-Spiel ↔ API-Football-Fixture
CREATE TABLE IF NOT EXISTS af_fixture_map (
    match_id    INT          NOT NULL,
    fixture_id  INT          NOT NULL,
    swapped     TINYINT(1)   NOT NULL DEFAULT 0,
    league_id   VARCHAR(10)  NULL,
    created_at  DATETIME     NOT NULL,
    PRIMARY KEY (match_id),
    KEY idx_af_fixture (fixture_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Vereins-Abos (DM-Benachrichtigungen)
CREATE TABLE IF NOT EXISTS team_subscriptions (
    user_id     BIGINT       NOT NULL,
    team_id     INT          NOT NULL,
    level       VARCHAR(10)  NOT NULL DEFAULT 'alles',
    created_at  DATETIME     NOT NULL,
    PRIMARY KEY (user_id, team_id),
    KEY idx_sub_team (team_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
