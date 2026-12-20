from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Generator

from match_engine import MatchEngine
from competition_model import (
    build_standings,
    build_serie_c_quadrangular_groups,
    serie_c_quadrangular_promoted,
    serie_c_quadrangular_rounds,
)
from coach_model import (
    COACH_TRAITS,
    develop_coach_skills,
    simulated_coach_profile,
    simulated_coach_reputation,
    simulated_coach_successor,
    neutral_coach_profile,
    simulated_coach_tactics,
    should_replace_ai_coach,
)
from world_catalog import verified_rating_from_source
from academy_model import (
    SCOUTING_DAYS,
    SCOUTING_LIMIT_PER_INTAKE,
    generate_youth_intake,
    scout_youth_prospect,
)
from retirement_model import (
    MINIMUM_RETIREMENT_AGE,
    create_retirement_legacy,
)
from player_specialties import (
    apply_hidden_specialty,
    has_guaranteed_penalty_specialty,
)
from player_interest import (
    evaluate_player_interest,
    player_market_preferences,
    simulated_club_affinity,
)
from tournament_model import (
    estimate_prize_money,
    qualification_paths_for_champion,
    qualification_paths_for_position,
)
from living_world import (
    club_phase,
    estimate_market_value_millions,
    generated_youth_profile,
    render_world_news,
    stable_number,
)


PASSWORD_ITERATIONS = 310_000
SESSION_LIFETIME_SECONDS = 60 * 60 * 24 * 30
SLOT_COUNT = 8
RULES_VERSION = "1"
class StoreError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class CareerStore:
    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self) -> Generator[sqlite3.Connection, None, None]:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    csrf_token TEXT NOT NULL,
                    expires_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS saves (
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    slot INTEGER NOT NULL CHECK (slot BETWEEN 1 AND 8),
                    club_id TEXT NOT NULL,
                    catalog_season_id TEXT,
                    career_name TEXT NOT NULL,
                    season_start INTEGER NOT NULL,
                    current_day INTEGER NOT NULL DEFAULT 1,
                    simulation_seed TEXT NOT NULL,
                    rules_version TEXT NOT NULL DEFAULT '1',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, slot)
                );

                CREATE TABLE IF NOT EXISTS career_events (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    actor_id TEXT,
                    payload_json TEXT NOT NULL,
                    reason_codes_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE,
                    UNIQUE (user_id, slot, idempotency_key)
                );

                CREATE TABLE IF NOT EXISTS scheduled_events (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    event_key TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    due_date TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    reason_codes_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'scheduled' CHECK (
                        status IN ('scheduled', 'processed', 'cancelled')
                    ),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE,
                    UNIQUE (user_id, slot, event_key)
                );

                CREATE INDEX IF NOT EXISTS idx_scheduled_events_due
                    ON scheduled_events(user_id, slot, status, due_date);

                CREATE TABLE IF NOT EXISTS clock_advances (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    days INTEGER NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE,
                    PRIMARY KEY (user_id, slot, idempotency_key)
                );

                CREATE TABLE IF NOT EXISTS career_player_conditions (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    player_id TEXT NOT NULL,
                    fitness REAL NOT NULL DEFAULT 100 CHECK (
                        fitness >= 0 AND fitness <= 100
                    ),
                    stamina_rating INTEGER NOT NULL CHECK (
                        stamina_rating >= 1 AND stamina_rating <= 100
                    ),
                    rating_origin TEXT NOT NULL CHECK (
                        rating_origin IN ('REAL', 'ESTIMATED', 'SIMULATED')
                    ),
                    rating_source TEXT NOT NULL,
                    rating_license TEXT,
                    rating_confidence REAL CHECK (
                        rating_confidence IS NULL OR (
                            rating_confidence >= 0 AND rating_confidence <= 1
                        )
                    ),
                    injury_type TEXT CHECK (
                        injury_type IS NULL OR injury_type IN ('MUSCLE', 'LCA')
                    ),
                    injury_return_date TEXT,
                    long_term_rating_penalty REAL NOT NULL DEFAULT 0 CHECK (
                        long_term_rating_penalty >= 0
                        AND long_term_rating_penalty <= 0.30
                    ),
                    competitive_rhythm REAL NOT NULL DEFAULT 100 CHECK (
                        competitive_rhythm >= 65 AND competitive_rhythm <= 100
                    ),
                    development_rating REAL NOT NULL DEFAULT 0 CHECK (
                        development_rating >= 0 AND development_rating <= 10
                    ),
                    rehab_until_date TEXT,
                    rehab_started_date TEXT,
                    last_played_date TEXT,
                    matches_played INTEGER NOT NULL DEFAULT 0,
                    total_minutes INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (user_id, slot, player_id),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_player_careers (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    player_id TEXT NOT NULL,
                    appearances INTEGER NOT NULL DEFAULT 0,
                    goals INTEGER NOT NULL DEFAULT 0,
                    assists INTEGER NOT NULL DEFAULT 0,
                    wins INTEGER NOT NULL DEFAULT 0,
                    draws INTEGER NOT NULL DEFAULT 0,
                    losses INTEGER NOT NULL DEFAULT 0,
                    recent_form REAL NOT NULL DEFAULT 50,
                    competitions_json TEXT NOT NULL DEFAULT '[]',
                    retired_at TEXT,
                    legacy_json TEXT,
                    PRIMARY KEY (user_id, slot, player_id),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_season_player_stats (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    season_id TEXT NOT NULL,
                    competition TEXT NOT NULL,
                    player_id TEXT NOT NULL,
                    player_name TEXT NOT NULL,
                    club_id TEXT NOT NULL,
                    position TEXT,
                    age INTEGER,
                    appearances INTEGER NOT NULL DEFAULT 0,
                    minutes INTEGER NOT NULL DEFAULT 0,
                    goals INTEGER NOT NULL DEFAULT 0,
                    assists INTEGER NOT NULL DEFAULT 0,
                    saves INTEGER NOT NULL DEFAULT 0,
                    rating_total REAL NOT NULL DEFAULT 0,
                    PRIMARY KEY (
                        user_id, slot, season_id, competition, player_id
                    ),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_individual_awards (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    season_id TEXT NOT NULL,
                    competition TEXT NOT NULL,
                    category TEXT NOT NULL,
                    winner_id TEXT NOT NULL,
                    winner_name TEXT NOT NULL,
                    stats_json TEXT NOT NULL,
                    awarded_on TEXT NOT NULL,
                    PRIMARY KEY (
                        user_id, slot, season_id, competition, category
                    ),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_lineups (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    player_ids_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, slot),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_b_team_lineups (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    player_ids_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, slot),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_player_roles (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    player_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (
                        role IN ('balanced', 'playmaker', 'finisher', 'runner', 'anchor')
                    ),
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, slot, player_id),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_tactics (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    formation TEXT NOT NULL CHECK (
                        formation IN (
                            '4-4-2', '4-3-3', '4-2-3-1', '4-1-4-1',
                            '4-4-1-1', '4-5-1', '4-1-2-1-2', '4-2-2-2',
                            '4-3-1-2', '4-3-2-1', '4-2-4', '3-5-2',
                            '3-4-3', '3-4-2-1', '3-4-1-2', '3-3-1-3',
                            '3-6-1', '5-3-2', '5-4-1', '5-2-3'
                        )
                    ),
                    style TEXT NOT NULL CHECK (
                        style IN (
                            'balanced', 'possession', 'pressing', 'counter',
                            'direct', 'tiki_taka', 'gegenpressing',
                            'defensive_block', 'attacking', 'wing_play',
                            'central_play', 'high_press', 'rapid_transitions',
                            'reactive', 'physical', 'positional'
                        )
                    ),
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, slot),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_club_coaches (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    club_id TEXT NOT NULL,
                    coach_id TEXT NOT NULL,
                    origin TEXT NOT NULL CHECK (origin = 'SIMULATED'),
                    skills_json TEXT NOT NULL,
                    traits_json TEXT NOT NULL DEFAULT '{}',
                    experience INTEGER NOT NULL DEFAULT 0,
                    reputation INTEGER NOT NULL DEFAULT 50,
                    loss_streak INTEGER NOT NULL DEFAULT 0,
                    matches_managed INTEGER NOT NULL DEFAULT 0,
                    wins INTEGER NOT NULL DEFAULT 0,
                    draws INTEGER NOT NULL DEFAULT 0,
                    losses INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, slot, club_id),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_coach_history (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    club_id TEXT NOT NULL,
                    coach_id TEXT NOT NULL,
                    origin TEXT NOT NULL CHECK (origin = 'SIMULATED'),
                    skills_json TEXT NOT NULL,
                    traits_json TEXT NOT NULL DEFAULT '{}',
                    experience INTEGER NOT NULL DEFAULT 0,
                    reputation INTEGER NOT NULL DEFAULT 50,
                    loss_streak INTEGER NOT NULL DEFAULT 0,
                    matches_managed INTEGER NOT NULL DEFAULT 0,
                    wins INTEGER NOT NULL DEFAULT 0,
                    draws INTEGER NOT NULL DEFAULT 0,
                    losses INTEGER NOT NULL DEFAULT 0,
                    appointed_at TEXT NOT NULL,
                    released_at TEXT,
                    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                    PRIMARY KEY (user_id, slot, club_id, coach_id),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_world_ticks (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    occurred_on TEXT NOT NULL,
                    PRIMARY KEY (user_id, slot, occurred_on),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_world_club_states (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    club_id TEXT NOT NULL,
                    momentum REAL NOT NULL DEFAULT 0
                        CHECK (momentum >= -100 AND momentum <= 100),
                    financial_health REAL NOT NULL
                        CHECK (financial_health >= 0 AND financial_health <= 100),
                    phase TEXT NOT NULL DEFAULT 'STABLE'
                        CHECK (phase IN ('CRISIS', 'STABLE', 'PEAK')),
                    recent_results_json TEXT NOT NULL DEFAULT '[]',
                    updated_on TEXT NOT NULL,
                    PRIMARY KEY (user_id, slot, club_id),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_player_market_values (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    player_id TEXT NOT NULL,
                    market_value_millions REAL NOT NULL
                        CHECK (market_value_millions >= 0),
                    initial_value_millions REAL NOT NULL
                        CHECK (initial_value_millions >= 0),
                    change_percent REAL NOT NULL DEFAULT 0,
                    reviewed_on TEXT NOT NULL,
                    origin TEXT NOT NULL DEFAULT 'SIMULATED'
                        CHECK (origin = 'SIMULATED'),
                    PRIMARY KEY (user_id, slot, player_id),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_world_youth (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    season_id TEXT NOT NULL,
                    player_id TEXT NOT NULL,
                    club_id TEXT NOT NULL,
                    player_name TEXT NOT NULL,
                    position TEXT NOT NULL,
                    age INTEGER NOT NULL CHECK (age BETWEEN 15 AND 19),
                    potential INTEGER NOT NULL CHECK (potential BETWEEN 1 AND 100),
                    technical_rating INTEGER NOT NULL
                        CHECK (technical_rating BETWEEN 1 AND 100),
                    discovered_on TEXT NOT NULL,
                    PRIMARY KEY (user_id, slot, player_id),
                    UNIQUE (user_id, slot, season_id, club_id, discovered_on),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_world_transfers (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    season_id TEXT NOT NULL,
                    player_id TEXT NOT NULL,
                    player_name TEXT NOT NULL,
                    from_club_id TEXT NOT NULL,
                    from_club_name TEXT NOT NULL,
                    to_club_id TEXT NOT NULL,
                    to_club_name TEXT NOT NULL,
                    transfer_date TEXT NOT NULL,
                    estimated_fee_millions REAL NOT NULL
                        CHECK (estimated_fee_millions >= 0),
                    transfer_type TEXT NOT NULL DEFAULT 'PERMANENT'
                        CHECK (transfer_type IN ('PERMANENT', 'LOAN')),
                    loan_end_date TEXT,
                    PRIMARY KEY (user_id, slot, season_id, player_id, transfer_date),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_career_world_transfers_player
                    ON career_world_transfers(user_id, slot, player_id, transfer_date);

                CREATE TABLE IF NOT EXISTS career_world_loans (
                    loan_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    season_id TEXT NOT NULL,
                    player_id TEXT NOT NULL,
                    player_name TEXT NOT NULL,
                    from_club_id TEXT NOT NULL,
                    from_club_name TEXT NOT NULL,
                    to_club_id TEXT NOT NULL,
                    to_club_name TEXT NOT NULL,
                    started_on TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'ACTIVE'
                        CHECK (status IN ('ACTIVE', 'RETURNED', 'SOLD')),
                    next_season_plan TEXT,
                    development_at_start REAL NOT NULL DEFAULT 0,
                    last_report_month TEXT,
                    reports_json TEXT NOT NULL DEFAULT '[]',
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_career_world_loans_active
                    ON career_world_loans(user_id, slot, status, end_date);

                CREATE TABLE IF NOT EXISTS career_world_swap_deals (
                    deal_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    season_id TEXT NOT NULL,
                    completed_on TEXT NOT NULL,
                    player_a_id TEXT NOT NULL,
                    player_a_name TEXT NOT NULL,
                    club_a_id TEXT NOT NULL,
                    player_b_id TEXT NOT NULL,
                    player_b_name TEXT NOT NULL,
                    club_b_id TEXT NOT NULL,
                    balance_payer_club_id TEXT,
                    balance_payment_millions REAL NOT NULL DEFAULT 0,
                    values_json TEXT NOT NULL,
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_market_shortlists (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    player_id TEXT NOT NULL,
                    player_name TEXT NOT NULL,
                    club_id TEXT NOT NULL,
                    club_name TEXT NOT NULL,
                    position TEXT,
                    contract_start_date TEXT,
                    contract_end_date TEXT,
                    source TEXT NOT NULL,
                    license TEXT NOT NULL,
                    source_date TEXT NOT NULL,
                    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, slot, player_id),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS career_youth_scouting (
                    user_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    intake_year INTEGER NOT NULL,
                    prospect_id TEXT NOT NULL,
                    requested_at TEXT NOT NULL,
                    due_date TEXT NOT NULL,
                    report_json TEXT,
                    PRIMARY KEY (user_id, slot, intake_year, prospect_id),
                    FOREIGN KEY (user_id, slot)
                        REFERENCES saves(user_id, slot) ON DELETE CASCADE
                );

                """
            )
            tactics_schema = connection.execute(
                """
                SELECT sql FROM sqlite_master
                WHERE type = 'table' AND name = 'career_tactics'
                """
            ).fetchone()["sql"]
            if "'4-1-4-1'" not in tactics_schema or "'tiki_taka'" not in tactics_schema:
                connection.execute(
                    "ALTER TABLE career_tactics RENAME TO career_tactics_legacy"
                )
                connection.execute(
                    """
                    CREATE TABLE career_tactics (
                        user_id TEXT NOT NULL,
                        slot INTEGER NOT NULL,
                        formation TEXT NOT NULL CHECK (
                            formation IN (
                                '4-4-2', '4-3-3', '4-2-3-1', '4-1-4-1',
                                '4-4-1-1', '4-5-1', '4-1-2-1-2',
                                '4-2-2-2', '4-3-1-2', '4-3-2-1',
                                '4-2-4', '3-5-2', '3-4-3', '3-4-2-1',
                                '3-4-1-2', '3-3-1-3', '3-6-1', '5-3-2',
                                '5-4-1', '5-2-3'
                            )
                        ),
                        style TEXT NOT NULL CHECK (
                            style IN (
                                'balanced', 'possession', 'pressing',
                                'counter', 'direct', 'tiki_taka',
                                'gegenpressing', 'defensive_block',
                                'attacking', 'wing_play', 'central_play',
                                'high_press', 'rapid_transitions', 'reactive',
                                'physical', 'positional'
                            )
                        ),
                        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY (user_id, slot),
                        FOREIGN KEY (user_id, slot)
                            REFERENCES saves(user_id, slot) ON DELETE CASCADE
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT INTO career_tactics (
                        user_id, slot, formation, style, updated_at
                    )
                    SELECT user_id, slot, formation, style, updated_at
                    FROM career_tactics_legacy
                    """
                )
                connection.execute("DROP TABLE career_tactics_legacy")
            shortlist_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(career_market_shortlists)"
                ).fetchall()
            }
            if "contract_start_date" not in shortlist_columns:
                connection.execute(
                    "ALTER TABLE career_market_shortlists ADD COLUMN contract_start_date TEXT"
                )
            if "contract_end_date" not in shortlist_columns:
                connection.execute(
                    "ALTER TABLE career_market_shortlists ADD COLUMN contract_end_date TEXT"
                )
            save_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(saves)").fetchall()
            }
            if "simulation_seed" not in save_columns:
                connection.execute(
                    "ALTER TABLE saves ADD COLUMN simulation_seed TEXT NOT NULL DEFAULT ''"
                )
            if "catalog_season_id" not in save_columns:
                connection.execute(
                    "ALTER TABLE saves ADD COLUMN catalog_season_id TEXT"
                )
            if "rules_version" not in save_columns:
                connection.execute(
                    "ALTER TABLE saves ADD COLUMN rules_version TEXT NOT NULL DEFAULT '1'"
                )
            player_condition_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(career_player_conditions)"
                ).fetchall()
            }
            if "injury_type" not in player_condition_columns:
                connection.execute(
                    "ALTER TABLE career_player_conditions ADD COLUMN injury_type TEXT"
                )
            if "injury_return_date" not in player_condition_columns:
                connection.execute(
                    "ALTER TABLE career_player_conditions ADD COLUMN injury_return_date TEXT"
                )
            if "long_term_rating_penalty" not in player_condition_columns:
                connection.execute(
                    "ALTER TABLE career_player_conditions ADD COLUMN long_term_rating_penalty REAL NOT NULL DEFAULT 0"
                )
            if "competitive_rhythm" not in player_condition_columns:
                connection.execute(
                    "ALTER TABLE career_player_conditions ADD COLUMN competitive_rhythm REAL NOT NULL DEFAULT 100"
                )
            if "rehab_until_date" not in player_condition_columns:
                connection.execute(
                    "ALTER TABLE career_player_conditions ADD COLUMN rehab_until_date TEXT"
                )
            if "rehab_started_date" not in player_condition_columns:
                connection.execute(
                    "ALTER TABLE career_player_conditions ADD COLUMN rehab_started_date TEXT"
                )
            if "development_rating" not in player_condition_columns:
                connection.execute(
                    "ALTER TABLE career_player_conditions ADD COLUMN development_rating REAL NOT NULL DEFAULT 0"
                )
            transfer_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(career_world_transfers)"
                ).fetchall()
            }
            if "loan_end_date" not in transfer_columns:
                connection.execute(
                    "ALTER TABLE career_world_transfers ADD COLUMN loan_end_date TEXT"
                )
            player_career_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(career_player_careers)"
                ).fetchall()
            }
            if "recent_form" not in player_career_columns:
                connection.execute(
                    "ALTER TABLE career_player_careers ADD COLUMN recent_form REAL NOT NULL DEFAULT 50"
                )
            if "assists" not in player_career_columns:
                connection.execute(
                    "ALTER TABLE career_player_careers ADD COLUMN assists INTEGER NOT NULL DEFAULT 0"
                )
            coach_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(career_club_coaches)"
                ).fetchall()
            }
            if "experience" not in coach_columns:
                connection.execute(
                    "ALTER TABLE career_club_coaches ADD COLUMN experience INTEGER NOT NULL DEFAULT 0"
                )
            if "reputation" not in coach_columns:
                connection.execute(
                    "ALTER TABLE career_club_coaches ADD COLUMN reputation INTEGER NOT NULL DEFAULT 50"
                )
            if "loss_streak" not in coach_columns:
                connection.execute(
                    "ALTER TABLE career_club_coaches ADD COLUMN loss_streak INTEGER NOT NULL DEFAULT 0"
                )
            if "traits_json" not in coach_columns:
                connection.execute(
                    "ALTER TABLE career_club_coaches ADD COLUMN traits_json TEXT NOT NULL DEFAULT '{}'"
                )
            history_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(career_coach_history)"
                ).fetchall()
            }
            if "loss_streak" not in history_columns:
                connection.execute(
                    "ALTER TABLE career_coach_history ADD COLUMN loss_streak INTEGER NOT NULL DEFAULT 0"
                )
            if "traits_json" not in history_columns:
                connection.execute(
                    "ALTER TABLE career_coach_history ADD COLUMN traits_json TEXT NOT NULL DEFAULT '{}'"
                )
            connection.execute(
                """
                INSERT OR IGNORE INTO career_coach_history (
                    user_id, slot, club_id, coach_id, origin, skills_json,
                    traits_json,
                    experience, reputation, loss_streak, matches_managed,
                    wins, draws, losses, appointed_at, active
                )
                SELECT user_id, slot, club_id, coach_id, origin, skills_json,
                    traits_json,
                    experience, reputation, loss_streak, matches_managed,
                    wins, draws, losses, created_at, 1
                FROM career_club_coaches
                """
            )

    @staticmethod
    def _password_hash(password: str, salt: bytes | None = None) -> str:
        password_salt = salt or secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), password_salt, PASSWORD_ITERATIONS
        )
        return (
            f"pbkdf2_sha256${PASSWORD_ITERATIONS}"
            f"${password_salt.hex()}${digest.hex()}"
        )

    @staticmethod
    def _verify_password(password: str, encoded_hash: str) -> bool:
        try:
            algorithm, iterations, salt_hex, expected_hex = encoded_hash.split("$")
            if algorithm != "pbkdf2_sha256":
                return False
            actual_hash = CareerStore._password_hash(
                password, bytes.fromhex(salt_hex)
            ).split("$")[-1]
            return hmac.compare_digest(actual_hash, expected_hex) and int(
                iterations
            ) == PASSWORD_ITERATIONS
        except (ValueError, TypeError):
            return False

    def register(self, email: str, display_name: str, password: str) -> dict[str, str]:
        normalized_email = email.strip().lower()
        name = display_name.strip()
        if (
            len(normalized_email) > 254
            or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized_email)
        ):
            raise StoreError(400, "Informe um e-mail válido.")
        if not name or len(name) > 60:
            raise StoreError(400, "O nome deve ter entre 1 e 60 caracteres.")
        if len(password) < 10 or len(password) > 128:
            raise StoreError(400, "A senha deve ter entre 10 e 128 caracteres.")

        user_id = str(uuid.uuid4())
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO users (id, email, display_name, password_hash)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        normalized_email,
                        name,
                        self._password_hash(password),
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise StoreError(409, "Já existe uma conta com este e-mail.") from error
        return {"id": user_id, "email": normalized_email, "display_name": name}

    def authenticate(self, email: str, password: str) -> dict[str, str]:
        normalized_email = email.strip().lower()
        with self._connect() as connection:
            user = connection.execute(
                "SELECT id, email, display_name, password_hash FROM users WHERE email = ?",
                (normalized_email,),
            ).fetchone()
        if user is None or not self._verify_password(password, user["password_hash"]):
            raise StoreError(401, "E-mail ou senha incorretos.")
        return {
            "id": user["id"],
            "email": user["email"],
            "display_name": user["display_name"],
        }

    def create_session(self, user_id: str) -> tuple[str, str]:
        token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(24)
        expires_at = int(time.time()) + SESSION_LIFETIME_SECONDS
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM sessions WHERE expires_at <= ?", (int(time.time()),)
            )
            connection.execute(
                """
                INSERT INTO sessions (token_hash, user_id, csrf_token, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (hashlib.sha256(token.encode()).hexdigest(), user_id, csrf_token, expires_at),
            )
        return token, csrf_token

    def get_session(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with self._connect() as connection:
            session = connection.execute(
                """
                SELECT users.id, users.email, users.display_name, sessions.csrf_token
                FROM sessions
                JOIN users ON users.id = sessions.user_id
                WHERE sessions.token_hash = ? AND sessions.expires_at > ?
                """,
                (token_hash, int(time.time())),
            ).fetchone()
            if session is None:
                return None
            save_rows = connection.execute(
                """
                SELECT slot, club_id, catalog_season_id, career_name, season_start,
                    current_day, created_at
                FROM saves WHERE user_id = ? ORDER BY slot
                """,
                (session["id"],),
            ).fetchall()
            saves = [dict(save) for save in save_rows]
            for save in saves:
                save["current_date"] = self._date_for_day(
                    save["season_start"], save["current_day"]
                ).isoformat()
        return {
            "user": {
                "id": session["id"],
                "email": session["email"],
                "display_name": session["display_name"],
            },
            "csrf_token": session["csrf_token"],
            "saves": [dict(save) for save in saves],
        }

    def delete_session(self, token: str | None) -> None:
        if not token:
            return
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM sessions WHERE token_hash = ?",
                (hashlib.sha256(token.encode()).hexdigest(),),
            )

    def create_save(
        self,
        user_id: str,
        slot: int,
        club_id: str,
        career_name: str,
        season_start: int,
        catalog_season_id: str | None = None,
        calendar_events: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Escolha um slot entre 1 e 8.")
        if not career_name.strip() or len(career_name.strip()) > 60:
            raise StoreError(400, "O nome do save deve ter entre 1 e 60 caracteres.")
        if not 1900 <= season_start <= 2200:
            raise StoreError(400, "A temporada informada é inválida.")
        if catalog_season_id is not None and not catalog_season_id.strip():
            raise StoreError(400, "A temporada importada é inválida.")

        initial_date = date(season_start, 1, 1)
        serialized_events: list[tuple[str, str, str, str, str]] = []
        seen_event_keys: set[str] = set()
        if calendar_events is not None and not isinstance(calendar_events, list):
            raise StoreError(400, "A agenda inicial possui formato inválido.")
        for event in calendar_events or []:
            if not isinstance(event, dict):
                raise StoreError(400, "A agenda inicial possui formato inválido.")
            encoded = self._encode_scheduled_event(
                event.get("event_key"),
                event.get("event_type"),
                event.get("due_date"),
                event.get("payload"),
                event.get("reason_codes"),
            )
            event_key, _, event_date, _, _ = encoded
            if event_date < initial_date.isoformat():
                raise StoreError(400, "A agenda inicial contém evento no passado.")
            if event_key in seen_event_keys:
                raise StoreError(400, "A agenda inicial contém eventos duplicados.")
            seen_event_keys.add(event_key)
            serialized_events.append(encoded)

        save = {
            "slot": slot,
            "club_id": club_id,
            "catalog_season_id": catalog_season_id,
            "career_name": career_name.strip(),
            "season_start": season_start,
            "current_day": 1,
            "current_date": date(season_start, 1, 1).isoformat(),
            "simulation_seed": secrets.token_hex(16),
            "rules_version": RULES_VERSION,
        }
        try:
            with self._connect() as connection:
                connection.execute(
                    """
                    INSERT INTO saves (
                        user_id, slot, club_id, catalog_season_id, career_name, season_start,
                        simulation_seed, rules_version
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        save["slot"],
                        save["club_id"],
                        save["catalog_season_id"],
                        save["career_name"],
                        save["season_start"],
                        save["simulation_seed"],
                        save["rules_version"],
                    ),
                )
                for event_key, event_type, due_date, payload_json, reasons_json in serialized_events:
                    connection.execute(
                        """
                        INSERT INTO scheduled_events (
                            id, user_id, slot, event_key, event_type, due_date,
                            payload_json, reason_codes_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(uuid.uuid4()),
                            user_id,
                            slot,
                            event_key,
                            event_type,
                            due_date,
                            payload_json,
                            reasons_json,
                        ),
                    )
        except sqlite3.IntegrityError as error:
            if "saves.user_id, saves.slot" in str(error):
                raise StoreError(409, "Este slot já está ocupado.") from error
            raise
        return {
            key: value
            for key, value in save.items()
            if key not in {"simulation_seed", "rules_version"}
        }

    def get_lineup_context(self, user_id: str, slot: int) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT club_id, catalog_season_id, season_start, current_day
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            lineup = connection.execute(
                """
                SELECT player_ids_json, updated_at
                FROM career_lineups WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            roles = connection.execute(
                """
                SELECT player_id, role FROM career_player_roles
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchall()
        return {
            "club_id": save["club_id"],
            "catalog_season_id": save["catalog_season_id"],
            "current_date": self._date_for_day(
                save["season_start"], save["current_day"]
            ).isoformat(),
            "player_ids": json.loads(lineup["player_ids_json"]) if lineup else [],
            "roles": {row["player_id"]: row["role"] for row in roles},
            "updated_at": lineup["updated_at"] if lineup else None,
        }

    def get_player_availability_states(
        self,
        user_id: str,
        slot: int,
        player_ids: list[str],
        as_of_date: str,
    ) -> dict[str, dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if (
            not isinstance(player_ids, list)
            or len(player_ids) > 400
            or any(not isinstance(player_id, str) or not player_id for player_id in player_ids)
            or len(player_ids) != len(set(player_ids))
        ):
            raise StoreError(400, "Lista de atletas inválida.")
        try:
            parsed_date = date.fromisoformat(as_of_date)
        except (TypeError, ValueError) as error:
            raise StoreError(400, "Data da avaliação física inválida.") from error
        if parsed_date.isoformat() != as_of_date:
            raise StoreError(400, "Data da avaliação física inválida.")
        if not player_ids:
            return {}
        placeholders = ",".join("?" for _ in player_ids)
        with self._connect() as connection:
            save = connection.execute(
                "SELECT club_id FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            rows = connection.execute(
                f"""
                SELECT players.player_id, conditions.injury_type,
                    conditions.injury_return_date,
                    conditions.long_term_rating_penalty,
                    careers.retired_at
                FROM (
                    SELECT player_id FROM career_player_conditions
                    WHERE user_id = ? AND slot = ?
                        AND player_id IN ({placeholders})
                    UNION
                    SELECT player_id FROM career_player_careers
                    WHERE user_id = ? AND slot = ?
                        AND player_id IN ({placeholders})
                ) AS players
                LEFT JOIN career_player_conditions AS conditions
                    ON conditions.user_id = ? AND conditions.slot = ?
                    AND conditions.player_id = players.player_id
                LEFT JOIN career_player_careers AS careers
                    ON careers.user_id = ? AND careers.slot = ?
                    AND careers.player_id = players.player_id
                """,
                (
                    user_id,
                    slot,
                    *player_ids,
                    user_id,
                    slot,
                    *player_ids,
                    user_id,
                    slot,
                    user_id,
                    slot,
                ),
            ).fetchall()
            active_loans = {
                row["player_id"]: {
                    "loaned_until": row["end_date"],
                    "loaned_to_club_id": row["to_club_id"],
                    "loaned_to_club_name": row["to_club_name"],
                }
                for row in connection.execute(
                    """
                    SELECT player_id, end_date, to_club_id, to_club_name
                    FROM career_world_loans
                    WHERE user_id = ? AND slot = ? AND from_club_id = ?
                        AND status = 'ACTIVE' AND started_on <= ?
                        AND end_date >= ? AND player_id IN ({})
                    """.format(placeholders),
                    (
                        user_id,
                        slot,
                        save["club_id"],
                        as_of_date,
                        as_of_date,
                        *player_ids,
                    ),
                ).fetchall()
            }
        availability = {
            row["player_id"]: {
                "injury_type": (
                    row["injury_type"]
                    if row["injury_return_date"] is not None
                    and row["injury_return_date"] > as_of_date
                    else None
                ),
                "return_date": (
                    row["injury_return_date"]
                    if row["injury_return_date"] is not None
                    and row["injury_return_date"] > as_of_date
                    else None
                ),
                "long_term_rating_penalty": row["long_term_rating_penalty"] or 0,
                "retired_at": (
                    row["retired_at"]
                    if row["retired_at"] is not None
                    and row["retired_at"] <= as_of_date
                    else None
                ),
                "retired": (
                    row["retired_at"] is not None
                    and row["retired_at"] <= as_of_date
                ),
                "origin": "SIMULATED",
            }
            for row in rows
            if (
                row["injury_return_date"] is not None
                and row["injury_return_date"] > as_of_date
            )
            or (row["long_term_rating_penalty"] or 0) > 0
            or (
                row["retired_at"] is not None
                and row["retired_at"] <= as_of_date
            )
        }
        for player_id, loan in active_loans.items():
            availability.setdefault(
                player_id,
                {
                    "injury_type": None,
                    "return_date": None,
                    "long_term_rating_penalty": 0,
                    "retired_at": None,
                    "retired": False,
                    "origin": "SIMULATED",
                },
            ).update({"loaned": True, **loan})
        return availability

    def get_player_career_records(
        self, user_id: str, slot: int, player_ids: list[str]
    ) -> dict[str, dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if (
            not isinstance(player_ids, list)
            or len(player_ids) > 900
            or any(not isinstance(player_id, str) or not player_id for player_id in player_ids)
            or len(player_ids) != len(set(player_ids))
        ):
            raise StoreError(400, "Lista de atletas inválida.")
        if not player_ids:
            return {}
        placeholders = ",".join("?" for _ in player_ids)
        with self._connect() as connection:
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            rows = connection.execute(
                f"""
                SELECT player_id, appearances, goals, wins, draws, losses,
                    competitions_json
                FROM career_player_careers
                WHERE user_id = ? AND slot = ?
                    AND player_id IN ({placeholders})
                """,
                (user_id, slot, *player_ids),
            ).fetchall()
        records = {
            row["player_id"]: {
                "appearances": row["appearances"],
                "goals": row["goals"],
                "wins": row["wins"],
                "draws": row["draws"],
                "losses": row["losses"],
                "competitions": json.loads(row["competitions_json"]),
            }
            for row in rows
        }
        return {
            player_id: records.get(
                player_id,
                {
                    "appearances": 0,
                    "goals": 0,
                    "wins": 0,
                    "draws": 0,
                    "losses": 0,
                    "competitions": [],
                },
            )
            for player_id in player_ids
        }

    def retire_player(
        self,
        user_id: str,
        slot: int,
        player_id: str,
        player_name: str,
        age: int,
        expected_date: str,
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(player_id, str) or not player_id or not isinstance(
            player_name, str
        ) or not player_name:
            raise StoreError(400, "Atleta inválido.")
        if (
            isinstance(age, bool)
            or not isinstance(age, int)
            or age < MINIMUM_RETIREMENT_AGE
        ):
            raise StoreError(
                409,
                f"A aposentadoria está disponível a partir dos {MINIMUM_RETIREMENT_AGE} anos.",
            )
        try:
            parsed_date = date.fromisoformat(expected_date)
        except (TypeError, ValueError) as error:
            raise StoreError(400, "Data da aposentadoria inválida.") from error
        if parsed_date.isoformat() != expected_date:
            raise StoreError(400, "Data da aposentadoria inválida.")

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                """
                SELECT season_start, current_day, simulation_seed
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            ).isoformat()
            if current_date != expected_date:
                raise StoreError(409, "O calendário avançou; recarregue a carreira.")
            record = connection.execute(
                """
                SELECT appearances, goals, wins, draws, losses, competitions_json,
                    retired_at
                FROM career_player_careers
                WHERE user_id = ? AND slot = ? AND player_id = ?
                """,
                (user_id, slot, player_id),
            ).fetchone()
            if record and record["retired_at"] is not None:
                raise StoreError(409, "Este atleta já se aposentou.")
            stats = {
                "appearances": record["appearances"] if record else 0,
                "goals": record["goals"] if record else 0,
                "wins": record["wins"] if record else 0,
                "draws": record["draws"] if record else 0,
                "losses": record["losses"] if record else 0,
                "competitions": (
                    json.loads(record["competitions_json"]) if record else []
                ),
            }
            legacy = create_retirement_legacy(
                save["simulation_seed"],
                player_id,
                player_name,
                age,
                stats["appearances"],
                stats["goals"],
                stats["wins"],
                stats["draws"],
                stats["losses"],
                stats["competitions"],
            )
            legacy["retirement_date"] = current_date
            connection.execute(
                """
                INSERT INTO career_player_careers (
                    user_id, slot, player_id, appearances, goals, wins, draws,
                    losses, competitions_json, retired_at, legacy_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (user_id, slot, player_id) DO UPDATE SET
                    retired_at = excluded.retired_at,
                    legacy_json = excluded.legacy_json
                """,
                (
                    user_id,
                    slot,
                    player_id,
                    stats["appearances"],
                    stats["goals"],
                    stats["wins"],
                    stats["draws"],
                    stats["losses"],
                    json.dumps(stats["competitions"], ensure_ascii=False),
                    current_date,
                    json.dumps(legacy, ensure_ascii=False, sort_keys=True),
                ),
            )
            connection.execute(
                """
                INSERT INTO career_events (
                    id, user_id, slot, idempotency_key, event_type, occurred_at,
                    actor_id, payload_json, reason_codes_json
                ) VALUES (?, ?, ?, ?, 'PLAYER_RETIRED', ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    user_id,
                    slot,
                    f"player-retired:{player_id}",
                    f"{current_date}T00:00:00Z",
                    player_id,
                    json.dumps(legacy, ensure_ascii=False, sort_keys=True),
                    json.dumps(
                        ["VERIFIED_AGE_ELIGIBLE", "LEGACY_SIMULATED"],
                        ensure_ascii=False,
                    ),
                ),
            )
        return legacy

    def get_retirement_history(
        self, user_id: str, slot: int
    ) -> list[dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            rows = connection.execute(
                """
                SELECT legacy_json FROM career_player_careers
                WHERE user_id = ? AND slot = ? AND retired_at IS NOT NULL
                    AND legacy_json IS NOT NULL
                ORDER BY retired_at DESC, player_id
                """,
                (user_id, slot),
            ).fetchall()
        return [json.loads(row["legacy_json"]) for row in rows]

    def get_player_tactical_profile(
        self, user_id: str, slot: int, player_id: str, as_of_date: str
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(player_id, str) or not player_id:
            raise StoreError(400, "Jogador inválido.")
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT simulation_seed FROM saves
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            role_row = connection.execute(
                """
                SELECT role FROM career_player_roles
                WHERE user_id = ? AND slot = ? AND player_id = ?
                """,
                (user_id, slot, player_id),
            ).fetchone()
            technical_ratings, technical_origins = self._technical_ratings(
                connection, player_id, save["simulation_seed"], as_of_date
            )
            condition = connection.execute(
                """
                SELECT long_term_rating_penalty FROM career_player_conditions
                WHERE user_id = ? AND slot = ? AND player_id = ?
                """,
                (user_id, slot, player_id),
            ).fetchone()
            penalty = condition["long_term_rating_penalty"] if condition else 0
            if penalty:
                technical_ratings = {
                    skill: max(1, round(rating * (1 - penalty)))
                    for skill, rating in technical_ratings.items()
                }
        player = {
            "role": role_row["role"] if role_row else "balanced",
            "technical_ratings": technical_ratings,
        }
        origins = set(technical_origins.values())
        rating_basis = (
            "MIXED"
            if penalty
            else "VERIFIED"
            if origins == {"REAL"}
            else "SIMULATED"
            if origins == {"SIMULATED"}
            else "MIXED"
        )
        return {
            **player,
            "technical_origins": technical_origins,
            "role_fit": MatchEngine.role_fit(player, player["role"]),
            "rating_basis": rating_basis,
            "long_term_rating_penalty": penalty,
        }

    def set_lineup(
        self,
        user_id: str,
        slot: int,
        player_ids: Any,
        available_player_ids: list[str],
        expected_date: str,
        roles: Any = None,
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if (
            not isinstance(player_ids, list)
            or len(player_ids) != MatchEngine.STARTING_PLAYERS
            or any(not isinstance(player_id, str) or not player_id for player_id in player_ids)
            or len(set(player_ids)) != len(player_ids)
        ):
            raise StoreError(400, "Selecione exatamente 11 jogadores diferentes.")
        available_ids = set(available_player_ids)
        if not set(player_ids) <= available_ids:
            raise StoreError(400, "A escalação inclui jogador fora do elenco ativo.")
        if not isinstance(expected_date, str):
            raise StoreError(400, "Data da escalação inválida.")
        if roles is not None and (
            not isinstance(roles, dict)
            or not set(roles) <= available_ids
            or any(
                not isinstance(player_id, str)
                or not isinstance(role, str)
                or role not in MatchEngine.ROLE_SKILLS
                for player_id, role in roles.items()
            )
        ):
            raise StoreError(400, "Funções individuais inválidas.")

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                """
                SELECT catalog_season_id, season_start, current_day
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            if not save["catalog_season_id"]:
                raise StoreError(400, "Este save não possui elenco importado.")
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            ).isoformat()
            if current_date != expected_date:
                raise StoreError(409, "O calendário avançou; recarregue o elenco.")
            connection.execute(
                """
                INSERT INTO career_lineups (user_id, slot, player_ids_json)
                VALUES (?, ?, ?)
                ON CONFLICT (user_id, slot) DO UPDATE SET
                    player_ids_json = excluded.player_ids_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (user_id, slot, json.dumps(player_ids, ensure_ascii=False)),
            )
            if roles is not None:
                for player_id, role in roles.items():
                    connection.execute(
                        """
                        INSERT INTO career_player_roles (
                            user_id, slot, player_id, role
                        ) VALUES (?, ?, ?, ?)
                        ON CONFLICT (user_id, slot, player_id) DO UPDATE SET
                            role = excluded.role,
                            updated_at = CURRENT_TIMESTAMP
                        """,
                        (user_id, slot, player_id, role),
                    )
            updated_at = connection.execute(
                """
                SELECT updated_at FROM career_lineups
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()["updated_at"]
            saved_roles = connection.execute(
                """
                SELECT player_id, role FROM career_player_roles
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchall()
        return {
            "player_ids": player_ids,
            "roles": {row["player_id"]: row["role"] for row in saved_roles},
            "updated_at": updated_at,
        }

    def get_b_team_lineup(self, user_id: str, slot: int) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            lineup = connection.execute(
                """
                SELECT player_ids_json, updated_at
                FROM career_b_team_lineups WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
        return (
            {
                "player_ids": json.loads(lineup["player_ids_json"]),
                "updated_at": lineup["updated_at"],
            }
            if lineup
            else {"player_ids": [], "updated_at": None}
        )

    def set_b_team_lineup(
        self,
        user_id: str,
        slot: int,
        player_ids: Any,
        available_player_ids: list[str],
        expected_date: str,
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if (
            not isinstance(player_ids, list)
            or len(player_ids) != MatchEngine.STARTING_PLAYERS
            or any(not isinstance(player_id, str) or not player_id for player_id in player_ids)
            or len(set(player_ids)) != len(player_ids)
        ):
            raise StoreError(400, "Selecione exatamente 11 jogadores diferentes para o Time B.")
        available_ids = set(available_player_ids)
        if not set(player_ids) <= available_ids:
            raise StoreError(400, "O Time B inclui jogador fora do elenco ativo.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                """
                SELECT catalog_season_id, season_start, current_day
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            if not save["catalog_season_id"]:
                raise StoreError(400, "Este save não possui elenco importado.")
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            ).isoformat()
            if current_date != expected_date:
                raise StoreError(409, "O calendário avançou; recarregue o elenco.")
            first_team = connection.execute(
                """
                SELECT player_ids_json FROM career_lineups
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if first_team is None:
                raise StoreError(409, "Defina primeiro os titulares do Time A.")
            first_team_ids = set(json.loads(first_team["player_ids_json"]))
            if (
                len(first_team_ids) != MatchEngine.STARTING_PLAYERS
                or not first_team_ids <= available_ids
            ):
                raise StoreError(
                    409,
                    "Defina primeiro 11 titulares ativos para o Time A.",
                )
            if first_team_ids & set(player_ids):
                raise StoreError(400, "Os times A e B não podem escalar os mesmos atletas.")
            connection.execute(
                """
                INSERT INTO career_b_team_lineups (user_id, slot, player_ids_json)
                VALUES (?, ?, ?)
                ON CONFLICT (user_id, slot) DO UPDATE SET
                    player_ids_json = excluded.player_ids_json,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (user_id, slot, json.dumps(player_ids, ensure_ascii=False)),
            )
            updated_at = connection.execute(
                """
                SELECT updated_at FROM career_b_team_lineups
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()["updated_at"]
        return {"player_ids": player_ids, "updated_at": updated_at}

    def get_tactics(self, user_id: str, slot: int) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            tactics = connection.execute(
                """
                SELECT formation, style, updated_at
                FROM career_tactics WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
        return (
            dict(tactics)
            if tactics
            else {"formation": "4-4-2", "style": "balanced", "updated_at": None}
        )

    @staticmethod
    def _ensure_club_coach(
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        club_id: str,
        simulation_seed: str,
    ) -> dict[str, Any]:
        profile = simulated_coach_profile(simulation_seed, club_id)
        reputation = simulated_coach_reputation(
            simulation_seed, club_id, profile["coach_id"]
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO career_club_coaches (
                user_id, slot, club_id, coach_id, origin, skills_json,
                traits_json,
                reputation
            ) VALUES (?, ?, ?, ?, 'SIMULATED', ?, ?, ?)
            """,
            (
                user_id,
                slot,
                club_id,
                profile["coach_id"],
                json.dumps(profile["skills"], sort_keys=True),
                json.dumps(profile["traits"], sort_keys=True),
                reputation,
            ),
        )
        row = connection.execute(
            """
            SELECT coach_id, origin, skills_json, traits_json, experience, reputation,
                loss_streak, matches_managed, wins, draws, losses
            FROM career_club_coaches
            WHERE user_id = ? AND slot = ? AND club_id = ?
            """,
            (user_id, slot, club_id),
        ).fetchone()
        try:
            traits = json.loads(row["traits_json"])
        except (TypeError, json.JSONDecodeError):
            traits = {}
        if not isinstance(traits, dict) or set(traits) != set(COACH_TRAITS):
            traits = profile["traits"]
            encoded_traits = json.dumps(traits, sort_keys=True)
            connection.execute(
                """
                UPDATE career_club_coaches SET traits_json = ?
                WHERE user_id = ? AND slot = ? AND club_id = ?
                """,
                (encoded_traits, user_id, slot, club_id),
            )
            connection.execute(
                """
                UPDATE career_coach_history SET traits_json = ?
                WHERE user_id = ? AND slot = ? AND club_id = ?
                    AND coach_id = ? AND active = 1
                """,
                (encoded_traits, user_id, slot, club_id, row["coach_id"]),
            )
        coach = {
            "coach_id": row["coach_id"],
            "origin": row["origin"],
            "skills": json.loads(row["skills_json"]),
            "traits": traits,
            "experience": row["experience"],
            "reputation": row["reputation"],
            "loss_streak": row["loss_streak"],
            "matches_managed": row["matches_managed"],
            "record": {
                "wins": row["wins"],
                "draws": row["draws"],
                "losses": row["losses"],
            },
        }
        connection.execute(
            """
            INSERT OR IGNORE INTO career_coach_history (
                user_id, slot, club_id, coach_id, origin, skills_json,
                traits_json,
                experience, reputation, loss_streak, matches_managed, wins,
                draws, losses, appointed_at, active
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, 1)
            """,
            (
                user_id,
                slot,
                club_id,
                coach["coach_id"],
                coach["origin"],
                json.dumps(coach["skills"], sort_keys=True),
                json.dumps(coach["traits"], sort_keys=True),
                coach["experience"],
                coach["reputation"],
                coach["loss_streak"],
                coach["matches_managed"],
                coach["record"]["wins"],
                coach["record"]["draws"],
                coach["record"]["losses"],
            ),
        )
        return coach

    def get_club_coach(self, user_id: str, slot: int) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
        return {
            "coach_id": None,
            "origin": "USER_CONTROLLED",
            "skills": None,
            "experience": None,
            "reputation": None,
            "matches_managed": None,
            "record": None,
            "candidates": [],
            "history": [],
        }

    def appoint_club_coach(
        self, user_id: str, slot: int, coach_id: str
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(coach_id, str) or not coach_id.strip() or len(coach_id) > 160:
            raise StoreError(400, "Selecione um treinador disponível.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
        raise StoreError(
            409,
            "Você é o técnico deste clube; a nomeação de staff é reservada à IA.",
        )

    @staticmethod
    def _record_coach_match(
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        club_id: str,
        simulation_seed: str,
        goals_for: int,
        goals_against: int,
    ) -> dict[str, Any]:
        row = connection.execute(
            """
            SELECT coach_id, skills_json, experience, reputation,
                loss_streak, matches_managed, wins, draws, losses
            FROM career_club_coaches
            WHERE user_id = ? AND slot = ? AND club_id = ?
            """,
            (user_id, slot, club_id),
        ).fetchone()
        experience = row["experience"] + 1
        reputation_change = (
            1 if goals_for > goals_against else -1 if goals_for < goals_against else 0
        )
        reputation = max(0, min(100, row["reputation"] + reputation_change))
        loss_streak = row["loss_streak"] + 1 if goals_for < goals_against else 0
        skills = develop_coach_skills(
            json.loads(row["skills_json"]),
            simulation_seed,
            row["coach_id"],
            experience,
        )
        connection.execute(
            """
            UPDATE career_club_coaches
            SET experience = ?, reputation = ?, loss_streak = ?, skills_json = ?,
                matches_managed = matches_managed + 1,
                wins = wins + ?, draws = draws + ?, losses = losses + ?
            WHERE user_id = ? AND slot = ? AND club_id = ?
            """,
            (
                experience,
                reputation,
                loss_streak,
                json.dumps(skills, sort_keys=True),
                int(goals_for > goals_against),
                int(goals_for == goals_against),
                int(goals_for < goals_against),
                user_id,
                slot,
                club_id,
            ),
        )
        connection.execute(
            """
            UPDATE career_coach_history
            SET experience = ?, reputation = ?, loss_streak = ?, skills_json = ?,
                matches_managed = matches_managed + 1,
                wins = wins + ?, draws = draws + ?, losses = losses + ?
            WHERE user_id = ? AND slot = ? AND club_id = ?
                AND coach_id = ? AND active = 1
            """,
            (
                experience,
                reputation,
                loss_streak,
                json.dumps(skills, sort_keys=True),
                int(goals_for > goals_against),
                int(goals_for == goals_against),
                int(goals_for < goals_against),
                user_id,
                slot,
                club_id,
                row["coach_id"],
            ),
        )
        return {
            "coach_id": row["coach_id"],
            "origin": "SIMULATED",
            "experience": experience,
            "reputation": reputation,
            "loss_streak": loss_streak,
            "matches_managed": row["matches_managed"] + 1,
            "record": {
                "wins": row["wins"] + int(goals_for > goals_against),
                "draws": row["draws"] + int(goals_for == goals_against),
                "losses": row["losses"] + int(goals_for < goals_against),
            },
        }

    @staticmethod
    def _review_ai_coach(
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        club_id: str,
        controlled_club_id: str,
        simulation_seed: str,
        occurred_on: str,
        match_record: dict[str, Any],
    ) -> dict[str, Any] | None:
        if club_id == controlled_club_id:
            return None
        current = connection.execute(
            """
            SELECT coach_id FROM career_club_coaches
            WHERE user_id = ? AND slot = ? AND club_id = ?
            """,
            (user_id, slot, club_id),
        ).fetchone()
        if current is None or current["coach_id"] != match_record["coach_id"]:
            return None
        if not should_replace_ai_coach(
            match_record["loss_streak"],
            match_record["record"],
        ):
            return None

        appointment_number = connection.execute(
            """
            SELECT COUNT(*) AS count FROM career_coach_history
            WHERE user_id = ? AND slot = ? AND club_id = ?
            """,
            (user_id, slot, club_id),
        ).fetchone()["count"] + 1
        successor = simulated_coach_successor(
            simulation_seed, club_id, appointment_number
        )
        connection.execute(
            """
            UPDATE career_coach_history
            SET active = 0, released_at = ?
            WHERE user_id = ? AND slot = ? AND club_id = ?
                AND coach_id = ? AND active = 1
            """,
            (
                occurred_on,
                user_id,
                slot,
                club_id,
                current["coach_id"],
            ),
        )
        connection.execute(
            """
            UPDATE career_club_coaches
            SET coach_id = ?, origin = 'SIMULATED', skills_json = ?,
                traits_json = ?,
                experience = 0, reputation = ?, loss_streak = 0,
                matches_managed = 0, wins = 0, draws = 0, losses = 0,
                created_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND slot = ? AND club_id = ?
            """,
            (
                successor["coach_id"],
                json.dumps(successor["skills"], sort_keys=True),
                json.dumps(successor["traits"], sort_keys=True),
                successor["reputation"],
                user_id,
                slot,
                club_id,
            ),
        )
        connection.execute(
            """
            INSERT INTO career_coach_history (
                user_id, slot, club_id, coach_id, origin, skills_json,
                traits_json,
                experience, reputation, loss_streak, matches_managed, wins,
                draws, losses, appointed_at, active
            ) VALUES (?, ?, ?, ?, 'SIMULATED', ?, ?, 0, ?, 0, 0, 0, 0, 0, ?, 1)
            """,
            (
                user_id,
                slot,
                club_id,
                successor["coach_id"],
                json.dumps(successor["skills"], sort_keys=True),
                json.dumps(successor["traits"], sort_keys=True),
                successor["reputation"],
                occurred_on,
            ),
        )
        connection.execute(
            """
            INSERT INTO career_events (
                id, user_id, slot, idempotency_key, event_type, occurred_at,
                actor_id, payload_json, reason_codes_json
            ) VALUES (?, ?, ?, ?, 'AI_COACH_REPLACED', ?, ?, ?, ?)
            ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
            """,
            (
                str(uuid.uuid4()),
                user_id,
                slot,
                f"ai-coach-review:{club_id}:{successor['coach_id']}",
                f"{occurred_on}T23:59:59Z",
                club_id,
                json.dumps(
                    {
                        "club_id": club_id,
                        "previous_coach_id": current["coach_id"],
                        "coach_id": successor["coach_id"],
                        "reason": "FIVE_LOSSES_AND_OVERALL_NEGATIVE_RECORD",
                        "form": {
                            "loss_streak": match_record["loss_streak"],
                            **match_record["record"],
                        },
                        "origin": "SIMULATED",
                    },
                    sort_keys=True,
                ),
                json.dumps(
                    [
                        "AI_CLUB_DECISION",
                        "FIVE_CONSECUTIVE_LOSSES",
                        "OVERALL_NEGATIVE_RECORD",
                        "SIMULATED_COACH",
                    ]
                ),
            ),
        )
        club_name = CareerStore._world_club_name(connection, club_id)
        CareerStore._append_world_news(
            connection,
            user_id,
            slot,
            f"coach-dismissal:{club_id}:{successor['coach_id']}",
            occurred_on,
            render_world_news(
                "fan_reactions",
                32,
                {
                    "clube": club_name,
                    "tecnico_principal": "o treinador simulado",
                    "vitorias": match_record["record"]["wins"],
                    "partidas": match_record["matches_managed"],
                },
            ),
            "pressão da torcida",
            "fan_reactions:32",
            {
                "club_id": club_id,
                "club_name": club_name,
                "previous_coach_id": current["coach_id"],
                "new_coach_id": successor["coach_id"],
            },
        )
        return {
            "club_id": club_id,
            "previous_coach_id": current["coach_id"],
            "coach_id": successor["coach_id"],
            "origin": "SIMULATED",
            "reason": "FIVE_LOSSES_AND_OVERALL_NEGATIVE_RECORD",
        }

    @staticmethod
    def _world_club_name(
        connection: sqlite3.Connection, club_id: str
    ) -> str:
        table_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'world_entities'"
        ).fetchone()
        if table_exists is None:
            return club_id
        row = connection.execute(
            "SELECT name FROM world_entities WHERE id = ? AND kind = 'club'",
            (club_id,),
        ).fetchone()
        return row["name"] if row else club_id

    @staticmethod
    def _append_world_news(
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        event_key: str,
        occurred_on: str,
        message: str,
        category: str,
        source_template: str | None,
        details: dict[str, Any] | None = None,
    ) -> None:
        payload = {
            "title": "Jornalismo dinâmico",
            "message": message,
            "category": category,
            "source_template": source_template,
            "origin": "SIMULATED",
            **(details or {}),
        }
        connection.execute(
            """
            INSERT INTO career_events (
                id, user_id, slot, idempotency_key, event_type, occurred_at,
                payload_json, reason_codes_json
            ) VALUES (?, ?, ?, ?, 'WORLD_NEWS', ?, ?, ?)
            ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
            """,
            (
                str(uuid.uuid4()),
                user_id,
                slot,
                f"world-news:{event_key}",
                f"{occurred_on}T20:00:00Z",
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                json.dumps(["SIMULATED_WORLD", category.upper()]),
            ),
        )

    def _record_world_club_result(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        club_id: str,
        save_seed: str,
        occurred_on: str,
        goals_for: int,
        goals_against: int,
    ) -> dict[str, Any]:
        existing = connection.execute(
            """
            SELECT momentum, financial_health, phase, recent_results_json
            FROM career_world_club_states
            WHERE user_id = ? AND slot = ? AND club_id = ?
            """,
            (user_id, slot, club_id),
        ).fetchone()
        if existing:
            momentum = existing["momentum"]
            financial_health = existing["financial_health"]
            previous_phase = existing["phase"]
            recent_results = json.loads(existing["recent_results_json"])
        else:
            momentum = 0.0
            financial_health = float(
                35 + stable_number(save_seed, f"{club_id}:financial-health", 51)
            )
            previous_phase = "STABLE"
            recent_results = []

        won = goals_for > goals_against
        drawn = goals_for == goals_against
        result = "W" if won else "D" if drawn else "L"
        result_change = 15 if won else 0 if drawn else -15
        momentum = max(
            -100.0,
            min(100.0, momentum * 0.78 + result_change + (goals_for - goals_against)),
        )
        financial_health = max(
            0.0,
            min(100.0, financial_health + (0.25 if won else -0.5 if not drawn else 0)),
        )
        recent_results = (recent_results + [result])[-5:]
        phase = club_phase(momentum, financial_health)
        connection.execute(
            """
            INSERT INTO career_world_club_states (
                user_id, slot, club_id, momentum, financial_health, phase,
                recent_results_json, updated_on
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (user_id, slot, club_id) DO UPDATE SET
                momentum = excluded.momentum,
                financial_health = excluded.financial_health,
                phase = excluded.phase,
                recent_results_json = excluded.recent_results_json,
                updated_on = excluded.updated_on
            """,
            (
                user_id,
                slot,
                club_id,
                momentum,
                financial_health,
                phase,
                json.dumps(recent_results),
                occurred_on,
            ),
        )
        if phase != previous_phase:
            club_name = self._world_club_name(connection, club_id)
            if phase == "CRISIS":
                wins = recent_results.count("W")
                message = render_world_news(
                    "fan_reactions",
                    32,
                    {
                        "clube": club_name,
                        "vitorias": wins,
                        "partidas": len(recent_results),
                        "tecnico_principal": "o treinador simulado",
                    },
                )
                category = "crise esportiva"
            elif phase == "PEAK":
                message = (
                    f"🔥 GRANDE FASE! O {club_name} vive uma sequência positiva "
                    "e ganhou confiança na temporada."
                )
                category = "boa fase"
            else:
                message = (
                    f"📊 MOMENTO DE ESTABILIDADE! O {club_name} saiu da faixa "
                    "simulada de crise/alta e tenta manter regularidade."
                )
                category = "momento do clube"
            self._append_world_news(
                connection,
                user_id,
                slot,
                f"club-phase:{club_id}:{occurred_on}:{phase}",
                occurred_on,
                message,
                category,
                f"fan_reactions:{32}" if phase == "CRISIS" else None,
                {
                    "club_id": club_id,
                    "club_name": club_name,
                    "phase": phase,
                    "momentum": round(momentum, 2),
                    "financial_health": round(financial_health, 2),
                    "financial_health_origin": "SIMULATED",
                },
            )
        return {
            "momentum": round(momentum, 2),
            "financial_health": round(financial_health, 2),
            "phase": phase,
            "recent_results": recent_results,
        }

    @staticmethod
    def _loan_performance(
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        loan: dict[str, Any],
        current_date: str,
    ) -> dict[str, Any]:
        appearances = minutes = goals = assists = 0
        rating_total = 0.0
        rows = connection.execute(
            """
            SELECT payload_json FROM career_events
            WHERE user_id = ? AND slot = ? AND event_type = 'MATCH_RESULT'
                AND occurred_at >= ? AND occurred_at <= ?
            ORDER BY occurred_at
            """,
            (
                user_id,
                slot,
                f"{loan['started_on']}T00:00:00Z",
                f"{current_date}T23:59:59Z",
            ),
        ).fetchall()
        for row in rows:
            result = json.loads(row["payload_json"])
            for player in result.get("player_updates", []):
                if (
                    player.get("player_id") != loan["player_id"]
                    or player.get("club_id") != loan["to_club_id"]
                    or player.get("minutes_played", 0) <= 0
                ):
                    continue
                appearances += 1
                minutes += player["minutes_played"]
                goals += player.get("goals", 0)
                assists += player.get("assists", 0)
                rating_total += player.get("player_rating", 0)
        condition = connection.execute(
            """
            SELECT fitness, development_rating FROM career_player_conditions
            WHERE user_id = ? AND slot = ? AND player_id = ?
            """,
            (user_id, slot, loan["player_id"]),
        ).fetchone()
        days = max(
            0,
            (
                date.fromisoformat(current_date)
                - date.fromisoformat(loan["started_on"])
            ).days,
        )
        average_rating = round(rating_total / appearances, 2) if appearances else None
        if loan["status"] == "ACTIVE" and days >= 30 and appearances == 0:
            recommendation = "FEW_OPPORTUNITIES"
        elif appearances >= 3 and average_rating is not None and average_rating >= 7:
            recommendation = "OUTSTANDING"
        else:
            recommendation = "ON_TRACK"
        development = (
            round(
                max(
                    0.0,
                    float(condition["development_rating"])
                    - loan["development_at_start"],
                ),
                2,
            )
            if condition
            else 0.0
        )
        return {
            "matches": appearances,
            "minutes": minutes,
            "goals": goals,
            "assists": assists,
            "average_rating": average_rating,
            "fitness": round(condition["fitness"], 1) if condition else None,
            "overall_evolution": development,
            "squad_status": recommendation,
            "recommendation": recommendation,
            "origin": "SIMULATED",
        }

    def create_player_loan(
        self,
        user_id: str,
        slot: int,
        player_id: str,
        player_name: str,
        destination_club_id: str,
        end_date: str,
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if any(not isinstance(value, str) or not value.strip() for value in (
            player_id, player_name, destination_club_id, end_date
        )):
            raise StoreError(400, "Dados do empréstimo inválidos.")
        try:
            if date.fromisoformat(end_date).isoformat() != end_date:
                raise ValueError
        except ValueError as error:
            raise StoreError(400, "Data de encerramento do empréstimo inválida.") from error
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                """
                SELECT club_id, catalog_season_id, simulation_seed,
                    season_start, current_day
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            if not save["catalog_season_id"]:
                raise StoreError(409, "Empréstimos exigem elencos importados.")
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            ).isoformat()
            if (
                destination_club_id == save["club_id"]
                or end_date <= current_date
                or (date.fromisoformat(end_date) - date.fromisoformat(current_date)).days > 365
            ):
                raise StoreError(400, "Escolha outro clube e um prazo de até 365 dias.")
            destination = connection.execute(
                """
                SELECT entities.name FROM world_entities AS entities
                JOIN season_clubs ON season_clubs.club_id = entities.id
                WHERE season_clubs.season_id = ? AND entities.id = ?
                    AND entities.kind = 'club'
                """,
                (save["catalog_season_id"], destination_club_id),
            ).fetchone()
            source = connection.execute(
                "SELECT name FROM world_entities WHERE id = ? AND kind = 'club'",
                (save["club_id"],),
            ).fetchone()
            if destination is None or source is None:
                raise StoreError(400, "O destino não pertence à temporada importada.")
            existing = connection.execute(
                """
                SELECT 1 FROM career_world_loans
                WHERE user_id = ? AND slot = ? AND player_id = ? AND status = 'ACTIVE'
                """,
                (user_id, slot, player_id),
            ).fetchone()
            if existing:
                raise StoreError(409, "Este atleta já está emprestado.")
            transfer_exists = connection.execute(
                """
                SELECT 1 FROM career_world_transfers
                WHERE user_id = ? AND slot = ? AND season_id = ?
                    AND player_id = ? AND transfer_date = ?
                """,
                (
                    user_id,
                    slot,
                    save["catalog_season_id"],
                    player_id,
                    current_date,
                ),
            ).fetchone()
            if transfer_exists:
                raise StoreError(409, "Este atleta já teve uma movimentação nesta data.")
            development = connection.execute(
                """
                SELECT development_rating FROM career_player_conditions
                WHERE user_id = ? AND slot = ? AND player_id = ?
                """,
                (user_id, slot, player_id),
            ).fetchone()
            development_at_start = (
                float(development["development_rating"]) if development else 0.0
            )
            loan_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO career_world_transfers (
                    user_id, slot, season_id, player_id, player_name,
                    from_club_id, from_club_name, to_club_id, to_club_name,
                    transfer_date, estimated_fee_millions, transfer_type,
                    loan_end_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'LOAN', ?)
                """,
                (
                    user_id,
                    slot,
                    save["catalog_season_id"],
                    player_id,
                    player_name,
                    save["club_id"],
                    source["name"],
                    destination_club_id,
                    destination["name"],
                    current_date,
                    end_date,
                ),
            )
            connection.execute(
                """
                INSERT INTO career_world_loans (
                    loan_id, user_id, slot, season_id, player_id, player_name,
                    from_club_id, from_club_name, to_club_id, to_club_name,
                    started_on, end_date, development_at_start,
                    last_report_month, reports_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]')
                """,
                (
                    loan_id,
                    user_id,
                    slot,
                    save["catalog_season_id"],
                    player_id,
                    player_name,
                    save["club_id"],
                    source["name"],
                    destination_club_id,
                    destination["name"],
                    current_date,
                    end_date,
                    development_at_start,
                    current_date[:7],
                ),
            )
            self._replace_player_in_future_fixtures(
                connection,
                user_id,
                slot,
                player_id,
                save["club_id"],
                destination_club_id,
                current_date,
            )
            for table in ("career_lineups", "career_b_team_lineups"):
                saved = connection.execute(
                    f"""
                    SELECT player_ids_json FROM {table}
                    WHERE user_id = ? AND slot = ?
                    """,
                    (user_id, slot),
                ).fetchone()
                if saved is not None:
                    selected = [
                        selected_id
                        for selected_id in json.loads(saved["player_ids_json"])
                        if selected_id != player_id
                    ]
                    connection.execute(
                        f"""
                        UPDATE {table} SET player_ids_json = ?,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE user_id = ? AND slot = ?
                        """,
                        (
                            json.dumps(selected, ensure_ascii=False),
                            user_id,
                            slot,
                        ),
                    )
            payload = {
                "title": f"Empréstimo · {player_name}",
                "player_id": player_id,
                "player_name": player_name,
                "from_club_id": save["club_id"],
                "from_club_name": source["name"],
                "to_club_id": destination_club_id,
                "to_club_name": destination["name"],
                "started_on": current_date,
                "end_date": end_date,
                "fee_millions": 0,
                "cash_effect": False,
                "origin": "SIMULATED",
            }
            connection.execute(
                """
                INSERT INTO career_events (
                    id, user_id, slot, idempotency_key, event_type,
                    occurred_at, payload_json, reason_codes_json
                ) VALUES (?, ?, ?, ?, 'PLAYER_LOANED', ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    user_id,
                    slot,
                    f"player-loan:{loan_id}",
                    f"{current_date}T12:00:00Z",
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(["USER_DECISION", "NO_FINANCIAL_TRANSACTION"]),
                ),
            )
        return payload

    def get_player_loans(self, user_id: str, slot: int) -> list[dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT season_start, current_day FROM saves
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            ).isoformat()
            loans = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT loan_id, season_id, player_id, player_name,
                        from_club_id, from_club_name, to_club_id, to_club_name,
                        started_on, end_date, status, next_season_plan,
                        development_at_start, reports_json
                    FROM career_world_loans
                    WHERE user_id = ? AND slot = ?
                    ORDER BY CASE status WHEN 'ACTIVE' THEN 0 ELSE 1 END,
                        started_on DESC
                    LIMIT 50
                    """,
                    (user_id, slot),
                ).fetchall()
            ]
            result = []
            for loan in loans:
                performance = self._loan_performance(
                    connection, user_id, slot, loan, current_date
                )
                result.append(
                    {
                        "loan_id": loan["loan_id"],
                        "player_id": loan["player_id"],
                        "player_name": loan["player_name"],
                        "from_club_id": loan["from_club_id"],
                        "from_club_name": loan["from_club_name"],
                        "to_club_id": loan["to_club_id"],
                        "to_club_name": loan["to_club_name"],
                        "started_on": loan["started_on"],
                        "end_date": loan["end_date"],
                        "status": loan["status"],
                        "next_season_plan": loan["next_season_plan"],
                        "performance": performance,
                        "reports": json.loads(loan["reports_json"]),
                    }
                )
        return result

    def decide_player_loan(
        self,
        user_id: str,
        slot: int,
        player_id: str,
        decision: str,
    ) -> dict[str, Any]:
        decisions = {"KEEP", "RETURN", "SELL", "INTEGRATE_NEXT_SEASON"}
        if decision not in decisions:
            raise StoreError(400, "Decisão de empréstimo inválida.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                """
                SELECT catalog_season_id, season_start, current_day
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            ).isoformat()
            loan = connection.execute(
                """
                SELECT * FROM career_world_loans
                WHERE user_id = ? AND slot = ? AND player_id = ?
                    AND status = 'ACTIVE'
                ORDER BY started_on DESC LIMIT 1
                """,
                (user_id, slot, player_id),
            ).fetchone()
            if loan is None:
                raise StoreError(409, "Não há empréstimo ativo para este jogador.")
            if decision == "KEEP":
                return {"decision": decision, "loan_id": loan["loan_id"]}
            if decision == "INTEGRATE_NEXT_SEASON":
                connection.execute(
                    """
                    UPDATE career_world_loans
                    SET next_season_plan = 'INTEGRATE'
                    WHERE loan_id = ?
                    """,
                    (loan["loan_id"],),
                )
                return {"decision": decision, "loan_id": loan["loan_id"]}
            if decision == "SELL":
                connection.execute(
                    """
                    UPDATE career_world_transfers
                    SET transfer_type = 'PERMANENT', loan_end_date = NULL
                    WHERE user_id = ? AND slot = ? AND season_id = ?
                        AND player_id = ? AND transfer_date = ?
                        AND transfer_type = 'LOAN'
                    """,
                    (
                        user_id,
                        slot,
                        loan["season_id"],
                        player_id,
                        loan["started_on"],
                    ),
                )
                connection.execute(
                    """
                    UPDATE career_world_loans
                    SET status = 'SOLD', end_date = ?
                    WHERE loan_id = ?
                    """,
                    (current_date, loan["loan_id"]),
                )
                decision_text = "Venda definitiva simulada; nenhuma taxa foi lançada no caixa."
            else:
                connection.execute(
                    """
                    INSERT INTO career_world_transfers (
                        user_id, slot, season_id, player_id, player_name,
                        from_club_id, from_club_name, to_club_id, to_club_name,
                        transfer_date, estimated_fee_millions, transfer_type
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'PERMANENT')
                    ON CONFLICT (
                        user_id, slot, season_id, player_id, transfer_date
                    ) DO UPDATE SET
                        from_club_id = excluded.from_club_id,
                        from_club_name = excluded.from_club_name,
                        to_club_id = excluded.to_club_id,
                        to_club_name = excluded.to_club_name,
                        transfer_type = 'PERMANENT',
                        loan_end_date = NULL
                    """,
                    (
                        user_id,
                        slot,
                        loan["season_id"],
                        player_id,
                        loan["player_name"],
                        loan["to_club_id"],
                        loan["to_club_name"],
                        loan["from_club_id"],
                        loan["from_club_name"],
                        current_date,
                    ),
                )
                self._replace_player_in_future_fixtures(
                    connection,
                    user_id,
                    slot,
                    player_id,
                    loan["to_club_id"],
                    loan["from_club_id"],
                    current_date,
                )
                connection.execute(
                    """
                    UPDATE career_world_loans
                    SET status = 'RETURNED', end_date = ?
                    WHERE loan_id = ?
                    """,
                    (current_date, loan["loan_id"]),
                )
                decision_text = "Retorno antecipado registrado; o elenco será atualizado."
            payload = {
                "title": f"Decisão sobre empréstimo · {loan['player_name']}",
                "player_id": player_id,
                "decision": decision,
                "description": decision_text,
                "origin": "SIMULATED",
            }
            connection.execute(
                """
                INSERT INTO career_events (
                    id, user_id, slot, idempotency_key, event_type,
                    occurred_at, payload_json, reason_codes_json
                ) VALUES (?, ?, ?, ?, 'LOAN_DECISION', ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    user_id,
                    slot,
                    f"loan-decision:{loan['loan_id']}:{decision}:{current_date}",
                    f"{current_date}T12:00:00Z",
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(["USER_DECISION", "NO_FINANCIAL_TRANSACTION"]),
                ),
            )
        return payload

    def _record_loan_monthly_reports(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        as_of_date: str,
    ) -> None:
        month = as_of_date[:7]
        loans = connection.execute(
            """
            SELECT * FROM career_world_loans
            WHERE user_id = ? AND slot = ? AND status = 'ACTIVE'
                AND started_on < ? AND end_date >= ?
                AND (last_report_month IS NULL OR last_report_month < ?)
            """,
            (user_id, slot, as_of_date, as_of_date, month),
        ).fetchall()
        for row in loans:
            loan = dict(row)
            report = self._loan_performance(
                connection, user_id, slot, loan, as_of_date
            )
            reports = json.loads(loan["reports_json"])
            reports.append({"month": month, **report})
            connection.execute(
                """
                UPDATE career_world_loans
                SET last_report_month = ?, reports_json = ?
                WHERE loan_id = ?
                """,
                (
                    month,
                    json.dumps(reports[-24:], ensure_ascii=False),
                    loan["loan_id"],
                ),
            )
            payload = {
                "title": f"Relatório mensal de empréstimo · {loan['player_name']}",
                "player_id": loan["player_id"],
                "player_name": loan["player_name"],
                "club_id": loan["to_club_id"],
                "club_name": loan["to_club_name"],
                "report_month": month,
                "performance": report,
                "origin": "SIMULATED",
            }
            self._append_world_news(
                connection,
                user_id,
                slot,
                f"loan-report:{loan['loan_id']}:{month}",
                as_of_date,
                (
                    f"{loan['player_name']} pelo {loan['to_club_name']}: "
                    f"{report['matches']} partidas, {report['minutes']} minutos, "
                    f"{report['goals']} gols, {report['assists']} assistências; "
                    f"situação {report['recommendation']}."
                ),
                "acompanhamento de empréstimo",
                None,
                payload,
            )

    def _process_due_loan_returns(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        as_of_date: str,
    ) -> None:
        loans = connection.execute(
            """
            SELECT * FROM career_world_loans
            WHERE user_id = ? AND slot = ? AND status = 'ACTIVE'
                AND end_date < ?
            ORDER BY end_date, player_id
            """,
            (user_id, slot, as_of_date),
        ).fetchall()
        for row in loans:
            loan = dict(row)
            connection.execute(
                """
                INSERT INTO career_world_transfers (
                    user_id, slot, season_id, player_id, player_name,
                    from_club_id, from_club_name, to_club_id, to_club_name,
                    transfer_date, estimated_fee_millions, transfer_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'PERMANENT')
                ON CONFLICT (
                    user_id, slot, season_id, player_id, transfer_date
                ) DO UPDATE SET
                    from_club_id = excluded.from_club_id,
                    from_club_name = excluded.from_club_name,
                    to_club_id = excluded.to_club_id,
                    to_club_name = excluded.to_club_name,
                    transfer_type = 'PERMANENT',
                    loan_end_date = NULL
                """,
                (
                    user_id,
                    slot,
                    loan["season_id"],
                    loan["player_id"],
                    loan["player_name"],
                    loan["to_club_id"],
                    loan["to_club_name"],
                    loan["from_club_id"],
                    loan["from_club_name"],
                    as_of_date,
                ),
            )
            self._replace_player_in_future_fixtures(
                connection,
                user_id,
                slot,
                loan["player_id"],
                loan["to_club_id"],
                loan["from_club_id"],
                as_of_date,
            )
            connection.execute(
                """
                UPDATE career_world_loans SET status = 'RETURNED'
                WHERE loan_id = ?
                """,
                (loan["loan_id"],),
            )
            self._append_world_news(
                connection,
                user_id,
                slot,
                f"loan-return:{loan['loan_id']}",
                as_of_date,
                (
                    f"🔙 EMPRÉSTIMO ENCERRADO! {loan['player_name']} retornou "
                    f"ao {loan['from_club_name']} após o período no "
                    f"{loan['to_club_name']}."
                ),
                "retorno de empréstimo",
                None,
                {
                    "player_id": loan["player_id"],
                    "player_name": loan["player_name"],
                    "from_club_id": loan["to_club_id"],
                    "to_club_id": loan["from_club_id"],
                    "origin": "SIMULATED",
                },
            )

    @staticmethod
    def _replace_player_in_future_fixtures(
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        player_id: str,
        from_club_id: str | None,
        to_club_id: str,
        effective_on: str,
    ) -> None:
        rows = connection.execute(
            """
            SELECT id, payload_json FROM scheduled_events
            WHERE user_id = ? AND slot = ? AND status = 'scheduled'
                AND event_type IN ('FIXTURE', 'FRIENDLY') AND due_date >= ?
            ORDER BY due_date, event_key
            """,
            (user_id, slot, effective_on),
        ).fetchall()
        for row in rows:
            payload = json.loads(row["payload_json"])
            changed = False
            for side, club_key, players_key in (
                ("home", "home_club_id", "home_player_ids"),
                ("away", "away_club_id", "away_player_ids"),
            ):
                if payload.get(club_key) == from_club_id:
                    old_players = payload.get(players_key, [])
                    updated = [item for item in old_players if item != player_id]
                    changed = changed or len(updated) != len(old_players)
                    payload[players_key] = updated
                if payload.get(club_key) == to_club_id:
                    current_players = payload.get(players_key, [])
                    if player_id not in current_players:
                        current_players.append(player_id)
                        payload[players_key] = current_players
                        changed = True
            if changed:
                connection.execute(
                    "UPDATE scheduled_events SET payload_json = ? WHERE id = ?",
                    (
                        json.dumps(payload, ensure_ascii=False, sort_keys=True),
                        row["id"],
                    ),
                )

    def _world_rosters(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        season_id: str,
        as_of_date: str,
    ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str]]:
        membership_rows = connection.execute(
            """
            SELECT membership.player_id, player.name AS player_name,
                membership.club_id, club.name AS club_name,
                membership.position, membership.contract_end_date,
                membership.source_date
            FROM squad_memberships AS membership
            JOIN world_entities AS player ON player.id = membership.player_id
            JOIN world_entities AS club ON club.id = membership.club_id
            WHERE membership.season_id = ?
                AND membership.valid_from <= ?
                AND (membership.valid_to IS NULL OR membership.valid_to >= ?)
            ORDER BY membership.player_id, membership.source_date DESC,
                membership.valid_from DESC
            """,
            (season_id, as_of_date, as_of_date),
        ).fetchall()
        club_rows = connection.execute(
            """
            SELECT DISTINCT season_clubs.club_id, world_entities.name
            FROM season_clubs
            JOIN world_entities ON world_entities.id = season_clubs.club_id
            WHERE season_clubs.season_id = ?
            ORDER BY world_entities.name
            """,
            (season_id,),
        ).fetchall()
        club_names = {row["club_id"]: row["name"] for row in club_rows}
        players_by_id: dict[str, dict[str, Any]] = {}
        for row in membership_rows:
            players_by_id.setdefault(
                row["player_id"],
                {
                    "player_id": row["player_id"],
                    "player_name": row["player_name"],
                    "club_id": row["club_id"],
                    "club_name": row["club_name"],
                    "position": row["position"],
                    "contract_end_date": row["contract_end_date"],
                    "age": self._world_player_age(
                        connection, row["player_id"], as_of_date
                    ),
                    "potential": None,
                },
            )
        transfers = connection.execute(
            """
            SELECT player_id, to_club_id
            FROM career_world_transfers
            WHERE user_id = ? AND slot = ? AND season_id = ?
                AND transfer_date <= ?
                AND (transfer_type != 'LOAN' OR loan_end_date >= ?)
            ORDER BY transfer_date, player_id
            """,
            (user_id, slot, season_id, as_of_date, as_of_date),
        ).fetchall()
        youth_rows = connection.execute(
            """
            SELECT player_id, player_name, club_id, position, age, potential,
                discovered_on
            FROM career_world_youth
            WHERE user_id = ? AND slot = ? AND season_id = ?
                AND discovered_on <= ?
            """,
            (user_id, slot, season_id, as_of_date),
        ).fetchall()
        for row in youth_rows:
            players_by_id.setdefault(
                row["player_id"],
                {
                    "player_id": row["player_id"],
                    "player_name": row["player_name"],
                    "club_id": row["club_id"],
                    "club_name": club_names.get(row["club_id"], row["club_id"]),
                    "position": row["position"],
                    "contract_end_date": None,
                    "age": row["age"]
                    + date.fromisoformat(as_of_date).year
                    - date.fromisoformat(row["discovered_on"]).year,
                    "potential": row["potential"],
                },
            )
        for transfer in transfers:
            player = players_by_id.get(transfer["player_id"])
            if player is not None:
                player["club_id"] = transfer["to_club_id"]
                player["club_name"] = club_names.get(
                    transfer["to_club_id"], transfer["to_club_id"]
                )
        rosters: dict[str, list[dict[str, Any]]] = {
            club_id: [] for club_id in club_names
        }
        for player in players_by_id.values():
            if player["club_id"] in rosters:
                rosters[player["club_id"]].append(player)
        return rosters, club_names

    def _refresh_world_market_values(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        season_id: str,
        simulation_seed: str,
        as_of_date: str,
    ) -> None:
        rosters, _ = self._world_rosters(
            connection, user_id, slot, season_id, as_of_date
        )
        for roster in rosters.values():
            for player in roster:
                self._refresh_player_market_value(
                    connection,
                    user_id,
                    slot,
                    player["player_id"],
                    simulation_seed,
                    season_id,
                    as_of_date,
                    True,
                    player,
                )

    def _generate_world_youth(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        season_id: str,
        controlled_club_id: str,
        simulation_seed: str,
        as_of_date: str,
    ) -> dict[str, Any] | None:
        club_rows = connection.execute(
            """
            SELECT DISTINCT season_clubs.club_id, world_entities.name
            FROM season_clubs
            JOIN world_entities ON world_entities.id = season_clubs.club_id
            WHERE season_clubs.season_id = ? AND season_clubs.club_id != ?
            ORDER BY season_clubs.club_id
            """,
            (season_id, controlled_club_id),
        ).fetchall()
        if len(club_rows) < 11:
            return None
        year = date.fromisoformat(as_of_date).year
        club = club_rows[
            stable_number(simulation_seed, f"world-youth-club:{year}", len(club_rows))
        ]
        prospect = generated_youth_profile(
            simulation_seed, club["club_id"], year
        )
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO career_world_youth (
                user_id, slot, season_id, player_id, club_id, player_name,
                position, age, potential, technical_rating, discovered_on
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                slot,
                season_id,
                prospect["player_id"],
                club["club_id"],
                prospect["name"],
                prospect["position"],
                prospect["age"],
                prospect["potential"],
                prospect["technical_rating"],
                as_of_date,
            ),
        )
        if cursor.rowcount == 0:
            return None
        self._replace_player_in_future_fixtures(
            connection,
            user_id,
            slot,
            prospect["player_id"],
            None,
            club["club_id"],
            as_of_date,
        )
        interested_clubs = [
            row for row in club_rows if row["club_id"] != club["club_id"]
        ]
        first_interested = interested_clubs[
            stable_number(
                simulation_seed,
                f"world-youth-interest:{year}:1",
                len(interested_clubs),
            )
        ]
        second_pool = [
            row for row in interested_clubs
            if row["club_id"] != first_interested["club_id"]
        ]
        second_interested = second_pool[
            stable_number(
                simulation_seed,
                f"world-youth-interest:{year}:2",
                len(second_pool),
            )
        ]
        self._append_world_news(
            connection,
            user_id,
            slot,
            f"world-youth:{prospect['player_id']}",
            as_of_date,
            render_world_news(
                "market",
                20,
                {
                    "jogador": prospect["name"],
                    "idade": prospect["age"],
                    "clube_1": first_interested["name"],
                    "clube_2": second_interested["name"],
                    "clube_atual": club["name"],
                },
            ),
            "joia da base",
            "market:20",
            {
                "club_id": club["club_id"],
                "player_id": prospect["player_id"],
                "player_name": prospect["name"],
                "age": prospect["age"],
                "origin": "SIMULATED",
                "potential_hidden": True,
            },
        )
        return {**prospect, "club_id": club["club_id"], "club_name": club["name"]}

    @staticmethod
    def _format_transfer_value(value: float) -> str:
        return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    def _simulate_ai_transfer(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        season_id: str,
        controlled_club_id: str,
        simulation_seed: str,
        as_of_date: str,
    ) -> dict[str, Any] | None:
        rosters, club_names = self._world_rosters(
            connection, user_id, slot, season_id, as_of_date
        )
        clubs = [club_id for club_id in sorted(rosters) if club_id != controlled_club_id]
        if len(clubs) < 11:
            return None
        states: dict[str, dict[str, Any]] = {}
        for club_id in clubs:
            self._ensure_club_coach(
                connection, user_id, slot, club_id, simulation_seed
            )
            state = connection.execute(
                """
                SELECT momentum, financial_health, phase
                FROM career_world_club_states
                WHERE user_id = ? AND slot = ? AND club_id = ?
                """,
                (user_id, slot, club_id),
            ).fetchone()
            if state is None:
                financial_health = float(
                    35 + stable_number(
                        simulation_seed, f"{club_id}:financial-health", 51
                    )
                )
                connection.execute(
                    """
                    INSERT INTO career_world_club_states (
                        user_id, slot, club_id, momentum, financial_health,
                        phase, recent_results_json, updated_on
                    ) VALUES (?, ?, ?, 0, ?, 'STABLE', '[]', ?)
                    """,
                    (
                        user_id,
                        slot,
                        club_id,
                        financial_health,
                        as_of_date,
                    ),
                )
                states[club_id] = {
                    "momentum": 0.0,
                    "financial_health": financial_health,
                    "phase": "STABLE",
                }
            else:
                states[club_id] = dict(state)

        strengths: dict[str, float] = {}
        player_ratings: dict[str, float] = {}
        for club_id in clubs:
            ratings_for_club: list[float] = []
            for player in rosters[club_id]:
                if player["player_id"] not in player_ratings:
                    youth = player["potential"] is not None
                    if youth:
                        rating = float(
                            connection.execute(
                                """
                                SELECT technical_rating FROM career_world_youth
                                WHERE user_id = ? AND slot = ? AND player_id = ?
                                """,
                                (user_id, slot, player["player_id"]),
                            ).fetchone()["technical_rating"]
                        )
                    else:
                        technical, _ = self._technical_ratings(
                            connection,
                            player["player_id"],
                            simulation_seed,
                            as_of_date,
                        )
                        rating = sum(
                            technical[skill]
                            for skill in MatchEngine.TECHNICAL_SKILLS
                        ) / len(MatchEngine.TECHNICAL_SKILLS)
                    player_ratings[player["player_id"]] = rating
                ratings_for_club.append(player_ratings[player["player_id"]])
            strengths[club_id] = (
                sum(ratings_for_club) / len(ratings_for_club)
                if ratings_for_club
                else 0.0
            )

        possible_moves: list[tuple[float, dict[str, Any], str]] = []
        for source_club in clubs:
            source_roster = rosters[source_club]
            if len(source_roster) < 18:
                continue
            source_position_counts: dict[str, int] = {}
            for member in source_roster:
                position = (member["position"] or "unknown").casefold()
                source_position_counts[position] = (
                    source_position_counts.get(position, 0) + 1
                )
            for player in source_roster:
                if player["age"] is not None and not 16 <= player["age"] <= 31:
                    continue
                rating = player_ratings[player["player_id"]]
                if rating < 55:
                    continue
                position = (player["position"] or "unknown").casefold()
                if source_position_counts.get(position, 0) < 2:
                    continue
                current_club_strength = strengths[source_club]
                destinations = []
                for destination in clubs:
                    if destination == source_club or len(rosters[destination]) < 15:
                        continue
                    gap = strengths[destination] - current_club_strength
                    if gap > 15:
                        continue
                    destination_needs = sum(
                        1
                        for member in rosters[destination]
                        if (member["position"] or "unknown").casefold()
                        == position
                    )
                    if destination_needs >= 5:
                        continue
                    destinations.append(
                        (
                            -destination_needs * 2
                            + max(-10, min(10, gap)) * 0.2
                            + states[destination]["financial_health"] * 0.015,
                            destination,
                        )
                    )
                if not destinations:
                    continue
                destinations.sort(reverse=True)
                destination_score, destination_club = destinations[0]
                preferences = stable_number(
                    simulation_seed,
                    f"world-transfer-player:{player['player_id']}:{as_of_date}",
                    100,
                )
                seller_pressure = (
                    25 if states[source_club]["phase"] == "CRISIS" else 0
                )
                move_score = (
                    rating
                    + (player.get("potential") or rating) * 0.2
                    + destination_score
                    + seller_pressure
                    + preferences * 0.08
                )
                possible_moves.append((move_score, player, destination_club))
        if not possible_moves:
            return None
        possible_moves.sort(
            key=lambda move: (
                move[0],
                move[1]["player_id"],
                move[2],
            ),
            reverse=True,
        )
        candidate = None
        for _, player, destination_club in possible_moves:
            source_club = player["club_id"]
            fee = self._refresh_player_market_value(
                connection,
                user_id,
                slot,
                player["player_id"],
                simulation_seed,
                season_id,
                as_of_date,
                False,
                player,
            )["market_value_millions"]
            financial_health = states[destination_club]["financial_health"]
            simulated_budget = 8 + financial_health * 0.65
            if fee > simulated_budget:
                continue
            recently_moved = connection.execute(
                """
                SELECT 1 FROM career_world_transfers
                WHERE user_id = ? AND slot = ? AND season_id = ?
                    AND player_id = ? AND transfer_date >= ?
                """,
                (
                    user_id,
                    slot,
                    season_id,
                    player["player_id"],
                    (date.fromisoformat(as_of_date) - timedelta(days=180)).isoformat(),
                ),
            ).fetchone()
            if recently_moved:
                continue
            candidate = (player, destination_club, fee)
            break
        if candidate is None:
            return None

        player, destination_club, fee = candidate
        source_club = player["club_id"]
        transfer_fee = round(fee * 1.08, 2)
        connection.execute(
            """
            INSERT INTO career_world_transfers (
                user_id, slot, season_id, player_id, player_name,
                from_club_id, from_club_name, to_club_id, to_club_name,
                transfer_date, estimated_fee_millions, transfer_type
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PERMANENT')
            """,
            (
                user_id,
                slot,
                season_id,
                player["player_id"],
                player["player_name"],
                source_club,
                club_names.get(source_club, source_club),
                destination_club,
                club_names.get(destination_club, destination_club),
                as_of_date,
                transfer_fee,
            ),
        )
        transfer_payload = {
            "player_id": player["player_id"],
            "player_name": player["player_name"],
            "from_club_id": source_club,
            "from_club_name": club_names.get(source_club, source_club),
            "to_club_id": destination_club,
            "to_club_name": club_names.get(destination_club, destination_club),
            "transfer_date": as_of_date,
            "estimated_fee_millions": transfer_fee,
            "currency": "BRL",
            "fee_origin": "ESTIMATED",
            "cash_credited": False,
            "origin": "SIMULATED",
        }
        connection.execute(
            """
            INSERT INTO career_events (
                id, user_id, slot, idempotency_key, event_type,
                occurred_at, actor_id, payload_json, reason_codes_json
            ) VALUES (?, ?, ?, ?, 'WORLD_TRANSFER', ?, ?, ?, ?)
            ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
            """,
            (
                str(uuid.uuid4()),
                user_id,
                slot,
                f"world-transfer:{player['player_id']}:{as_of_date}",
                f"{as_of_date}T12:00:00Z",
                player["player_id"],
                json.dumps(transfer_payload, ensure_ascii=False, sort_keys=True),
                json.dumps(["SIMULATED_WORLD", "TRANSFER_FEE_ESTIMATED"]),
            ),
        )
        self._replace_player_in_future_fixtures(
            connection,
            user_id,
            slot,
            player["player_id"],
            source_club,
            destination_club,
            as_of_date,
        )
        message = render_world_news(
            "market",
            5,
            {
                "clube_interessado": club_names.get(
                    destination_club, destination_club
                ),
                "jogador": player["player_name"],
                "clube_atual": club_names.get(source_club, source_club),
                "valor": self._format_transfer_value(transfer_fee),
            },
        )
        self._append_world_news(
            connection,
            user_id,
            slot,
            f"transfer:{player['player_id']}:{as_of_date}",
            as_of_date,
            message,
            "transferência da IA",
            "market:5",
            transfer_payload,
        )
        return {
            "player_id": player["player_id"],
            "from_club_id": source_club,
            "to_club_id": destination_club,
            "estimated_fee_millions": transfer_fee,
        }

    def _simulate_ai_swap(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        season_id: str,
        controlled_club_id: str,
        simulation_seed: str,
        as_of_date: str,
    ) -> dict[str, Any] | None:
        if stable_number(
            simulation_seed, f"world-swap-chance:{as_of_date}", 100
        ) >= 20:
            return None
        rosters, club_names = self._world_rosters(
            connection, user_id, slot, season_id, as_of_date
        )
        clubs = sorted(
            club_id for club_id, roster in rosters.items()
            if club_id != controlled_club_id and len(roster) >= 18
        )
        if len(clubs) < 2:
            return None
        rating_cache: dict[str, float] = {}
        strength_cache: dict[str, float] = {}

        def technical_rating(player: dict[str, Any]) -> float:
            if player["player_id"] not in rating_cache:
                ratings, _ = self._technical_ratings(
                    connection,
                    player["player_id"],
                    simulation_seed,
                    as_of_date,
                )
                rating_cache[player["player_id"]] = sum(
                    ratings[skill] for skill in MatchEngine.TECHNICAL_SKILLS
                ) / len(MatchEngine.TECHNICAL_SKILLS)
            return rating_cache[player["player_id"]]

        def club_strength(club_id: str) -> float:
            if club_id not in strength_cache:
                ratings = [technical_rating(player) for player in rosters[club_id]]
                strength_cache[club_id] = (
                    sum(ratings) / len(ratings) if ratings else 50.0
                )
            return strength_cache[club_id]

        def player_accepts_move(
            player: dict[str, Any],
            current_club_id: str,
            destination_club_id: str,
        ) -> bool:
            preferences = player_market_preferences(
                simulation_seed,
                player["player_id"],
                age=player.get("age"),
            )
            position = (player.get("position") or "").casefold()
            return evaluate_player_interest(
                preferences,
                club_strength(destination_club_id),
                club_strength(current_club_id),
                sum(
                    (member.get("position") or "").casefold() == position
                    for member in rosters[destination_club_id]
                ),
                sum(
                    (member.get("position") or "").casefold() == position
                    for member in rosters[current_club_id]
                ),
                age=player.get("age"),
            )["status"] != "DESAFIADOR"

        possible: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
        for index, club_a_id in enumerate(clubs):
            roster_a = rosters[club_a_id]
            counts_a: dict[str, int] = {}
            for player in roster_a:
                position = (player.get("position") or "").casefold()
                counts_a[position] = counts_a.get(position, 0) + 1
            for club_b_id in clubs[index + 1:]:
                roster_b = rosters[club_b_id]
                counts_b: dict[str, int] = {}
                for player in roster_b:
                    position = (player.get("position") or "").casefold()
                    counts_b[position] = counts_b.get(position, 0) + 1
                for player_a in roster_a:
                    position_a = (player_a.get("position") or "").casefold()
                    age_a = player_a.get("age")
                    rating_a = technical_rating(player_a)
                    if not position_a or age_a is None or not 17 <= age_a <= 31:
                        continue
                    if rating_a < 55 or counts_a.get(position_a, 0) < 2:
                        continue
                    for player_b in roster_b:
                        position_b = (player_b.get("position") or "").casefold()
                        age_b = player_b.get("age")
                        if (
                            not position_b
                            or age_b is None
                            or not 17 <= age_b <= 31
                            or position_a == position_b
                            or counts_a.get(position_b, 0) >= 4
                            or counts_b.get(position_a, 0) >= 4
                            or counts_b.get(position_b, 0) < 2
                        ):
                            continue
                        rating_b = technical_rating(player_b)
                        if rating_b < 55 or abs(rating_a - rating_b) > 15:
                            continue
                        if not player_accepts_move(
                            player_a, club_a_id, club_b_id
                        ) or not player_accepts_move(
                            player_b, club_b_id, club_a_id
                        ):
                            continue
                        recent_move = connection.execute(
                            """
                            SELECT 1 FROM career_world_transfers
                            WHERE user_id = ? AND slot = ? AND season_id = ?
                                AND player_id IN (?, ?) AND transfer_date >= ?
                            LIMIT 1
                            """,
                            (
                                user_id,
                                slot,
                                season_id,
                                player_a["player_id"],
                                player_b["player_id"],
                                (
                                    date.fromisoformat(as_of_date)
                                    - timedelta(days=180)
                                ).isoformat(),
                            ),
                        ).fetchone()
                        if recent_move:
                            continue
                        balance = abs(rating_a - rating_b)
                        possible.append((balance, player_a, player_b))
        if not possible:
            return None
        possible.sort(
            key=lambda item: (
                item[0],
                item[1]["player_id"],
                item[2]["player_id"],
            )
        )
        balance, player_a, player_b = possible[0]
        club_a_id = player_a["club_id"]
        club_b_id = player_b["club_id"]
        value_a = self._refresh_player_market_value(
            connection, user_id, slot, player_a["player_id"], simulation_seed,
            season_id, as_of_date, False, player_a,
        )["market_value_millions"]
        value_b = self._refresh_player_market_value(
            connection, user_id, slot, player_b["player_id"], simulation_seed,
            season_id, as_of_date, False, player_b,
        )["market_value_millions"]
        cash_balance = round(abs(value_a - value_b), 2)
        balance_payer = (
            club_b_id if value_a > value_b
            else club_a_id if value_b > value_a
            else None
        )
        if cash_balance > 35:
            return None
        name_a = club_names.get(club_a_id, club_a_id)
        name_b = club_names.get(club_b_id, club_b_id)
        fee_a_to_b = cash_balance if balance_payer == club_b_id else 0
        fee_b_to_a = cash_balance if balance_payer == club_a_id else 0
        for player, source_id, destination_id, source_name, destination_name, fee in (
            (
                player_a, club_a_id, club_b_id, name_a, name_b, fee_a_to_b,
            ),
            (
                player_b, club_b_id, club_a_id, name_b, name_a, fee_b_to_a,
            ),
        ):
            connection.execute(
                """
                INSERT INTO career_world_transfers (
                    user_id, slot, season_id, player_id, player_name,
                    from_club_id, from_club_name, to_club_id, to_club_name,
                    transfer_date, estimated_fee_millions, transfer_type
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PERMANENT')
                """,
                (
                    user_id, slot, season_id, player["player_id"],
                    player["player_name"], source_id, source_name,
                    destination_id, destination_name, as_of_date, fee,
                ),
            )
            self._replace_player_in_future_fixtures(
                connection, user_id, slot, player["player_id"],
                source_id, destination_id, as_of_date,
            )
        deal_id = str(uuid.uuid4())
        values = {
            "player_a_value_millions": value_a,
            "player_b_value_millions": value_b,
            "estimated_balance_millions": cash_balance,
            "balance_payer_club_id": balance_payer,
            "cash_effect": False,
            "origin": "SIMULATED",
        }
        connection.execute(
            """
            INSERT INTO career_world_swap_deals (
                deal_id, user_id, slot, season_id, completed_on,
                player_a_id, player_a_name, club_a_id,
                player_b_id, player_b_name, club_b_id,
                balance_payer_club_id, balance_payment_millions, values_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                deal_id, user_id, slot, season_id, as_of_date,
                player_a["player_id"], player_a["player_name"], club_a_id,
                player_b["player_id"], player_b["player_name"], club_b_id,
                balance_payer, cash_balance,
                json.dumps(values, ensure_ascii=False),
            ),
        )
        payload = {
            "title": f"Troca simulada · {name_a} e {name_b}",
            "deal_id": deal_id,
            "season_id": season_id,
            "completed_on": as_of_date,
            "players": [
                {
                    "player_id": player_a["player_id"],
                    "player_name": player_a["player_name"],
                    "from_club_id": club_a_id,
                    "from_club_name": name_a,
                    "to_club_id": club_b_id,
                    "to_club_name": name_b,
                    "market_value_millions": value_a,
                },
                {
                    "player_id": player_b["player_id"],
                    "player_name": player_b["player_name"],
                    "from_club_id": club_b_id,
                    "from_club_name": name_b,
                    "to_club_id": club_a_id,
                    "to_club_name": name_a,
                    "market_value_millions": value_b,
                },
            ],
            **values,
        }
        connection.execute(
            """
            INSERT INTO career_events (
                id, user_id, slot, idempotency_key, event_type,
                occurred_at, payload_json, reason_codes_json
            ) VALUES (?, ?, ?, ?, 'WORLD_SWAP', ?, ?, ?)
            """,
            (
                str(uuid.uuid4()), user_id, slot,
                f"world-swap:{deal_id}", f"{as_of_date}T12:00:00Z",
                json.dumps(payload, ensure_ascii=False),
                json.dumps(["SIMULATED_WORLD", "PLAYER_SWAP"]),
            ),
        )
        self._append_world_news(
            connection, user_id, slot, f"world-swap:{deal_id}", as_of_date,
            (
                f"🔄 TROCA DE JOGADORES! {name_a} e {name_b} acertaram "
                f"uma negociação envolvendo {player_a['player_name']} e "
                f"{player_b['player_name']}. O equilíbrio estimado foi de "
                f"R$ {self._format_transfer_value(cash_balance)} milhões; "
                "valores sem efeito no caixa da carreira."
            ),
            "troca de jogadores",
            None,
            payload,
        )
        return payload

    def _simulate_ai_coach_move(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        season_id: str,
        controlled_club_id: str,
        simulation_seed: str,
        as_of_date: str,
    ) -> dict[str, Any] | None:
        clubs = connection.execute(
            """
            SELECT DISTINCT season_clubs.club_id, world_entities.name
            FROM season_clubs
            JOIN world_entities ON world_entities.id = season_clubs.club_id
            WHERE season_clubs.season_id = ? AND season_clubs.club_id != ?
            ORDER BY season_clubs.club_id
            """,
            (season_id, controlled_club_id),
        ).fetchall()
        if len(clubs) < 11:
            return None
        club_names = {row["club_id"]: row["name"] for row in clubs}
        for club in clubs:
            self._ensure_club_coach(
                connection, user_id, slot, club["club_id"], simulation_seed
            )
        coach_rows = connection.execute(
            """
            SELECT club_id, coach_id, skills_json, traits_json, experience,
                reputation, matches_managed, wins, draws, losses
            FROM career_club_coaches
            WHERE user_id = ? AND slot = ?
            """,
            (user_id, slot),
        ).fetchall()
        coaches = {row["club_id"]: dict(row) for row in coach_rows}
        states = {
            row["club_id"]: row["phase"]
            for row in connection.execute(
                """
                SELECT club_id, phase FROM career_world_club_states
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchall()
        }
        sources = []
        for club in clubs:
            source_id = club["club_id"]
            coach = coaches.get(source_id)
            if coach is None:
                continue
            traits = json.loads(coach["traits_json"])
            if (
                traits["ambition"] < 70
                or traits["loyalty"] > 35
                or coach["reputation"] < 50
                or coach["matches_managed"] < 4
            ):
                continue
            sources.append((coach["reputation"] + traits["ambition"], source_id, traits))
        sources.sort(reverse=True)
        for _, source_id, source_traits in sources:
            source_coach = coaches[source_id]
            destinations = [
                (club_id, coach)
                for club_id, coach in coaches.items()
                if club_id != source_id
                and states.get(club_id) == "CRISIS"
                and coach["reputation"] <= 45
                and connection.execute(
                    """
                    SELECT 1 FROM career_coach_history
                    WHERE user_id = ? AND slot = ? AND club_id = ?
                        AND coach_id = ?
                    """,
                    (user_id, slot, club_id, source_coach["coach_id"]),
                ).fetchone()
                is None
            ]
            if not destinations:
                continue
            destinations.sort(
                key=lambda item: (
                    -item[1]["reputation"],
                    item[0],
                )
            )
            destination_id, destination_coach = destinations[0]
            move_chance = max(
                10,
                min(
                    85,
                    25
                    + source_traits["ambition"] * 0.45
                    - source_traits["loyalty"] * 0.25
                    + max(0, 50 - destination_coach["reputation"]) * 0.2,
                ),
            )
            if stable_number(
                simulation_seed,
                f"coach-move:{source_id}:{destination_id}:{as_of_date}",
                100,
            ) >= move_chance:
                continue

            source_appointment_count = connection.execute(
                """
                SELECT COUNT(*) AS count FROM career_coach_history
                WHERE user_id = ? AND slot = ? AND club_id = ?
                """,
                (user_id, slot, source_id),
            ).fetchone()["count"]
            successor = simulated_coach_successor(
                simulation_seed, source_id, max(2, source_appointment_count + 1)
            )
            connection.execute(
                """
                UPDATE career_coach_history
                SET active = 0, released_at = ?
                WHERE user_id = ? AND slot = ? AND club_id = ?
                    AND coach_id = ? AND active = 1
                """,
                (as_of_date, user_id, slot, source_id, source_coach["coach_id"]),
            )
            connection.execute(
                """
                UPDATE career_coach_history
                SET active = 0, released_at = ?
                WHERE user_id = ? AND slot = ? AND club_id = ?
                    AND coach_id = ? AND active = 1
                """,
                (
                    as_of_date,
                    user_id,
                    slot,
                    destination_id,
                    destination_coach["coach_id"],
                ),
            )
            connection.execute(
                """
                UPDATE career_club_coaches
                SET coach_id = ?, skills_json = ?, traits_json = ?,
                    experience = 0, reputation = ?, loss_streak = 0,
                    matches_managed = 0, wins = 0, draws = 0, losses = 0,
                    created_at = CURRENT_TIMESTAMP
                WHERE user_id = ? AND slot = ? AND club_id = ?
                """,
                (
                    successor["coach_id"],
                    json.dumps(successor["skills"], sort_keys=True),
                    json.dumps(successor["traits"], sort_keys=True),
                    successor["reputation"],
                    user_id,
                    slot,
                    source_id,
                ),
            )
            connection.execute(
                """
                INSERT INTO career_coach_history (
                    user_id, slot, club_id, coach_id, origin, skills_json,
                    traits_json, experience, reputation, loss_streak,
                    matches_managed, wins, draws, losses, appointed_at, active
                ) VALUES (?, ?, ?, ?, 'SIMULATED', ?, ?, 0, ?, 0, 0, 0, 0, 0, ?, 1)
                """,
                (
                    user_id,
                    slot,
                    source_id,
                    successor["coach_id"],
                    json.dumps(successor["skills"], sort_keys=True),
                    json.dumps(successor["traits"], sort_keys=True),
                    successor["reputation"],
                    as_of_date,
                ),
            )
            connection.execute(
                """
                UPDATE career_club_coaches
                SET coach_id = ?, skills_json = ?, traits_json = ?,
                    experience = ?, reputation = ?, loss_streak = ?,
                    matches_managed = ?, wins = ?, draws = ?, losses = ?,
                    created_at = CURRENT_TIMESTAMP
                WHERE user_id = ? AND slot = ? AND club_id = ?
                """,
                (
                    source_coach["coach_id"],
                    source_coach["skills_json"],
                    source_coach["traits_json"],
                    source_coach["experience"],
                    source_coach["reputation"],
                    0,
                    source_coach["matches_managed"],
                    source_coach["wins"],
                    source_coach["draws"],
                    source_coach["losses"],
                    user_id,
                    slot,
                    destination_id,
                ),
            )
            connection.execute(
                """
                INSERT INTO career_coach_history (
                    user_id, slot, club_id, coach_id, origin, skills_json,
                    traits_json, experience, reputation, loss_streak,
                    matches_managed, wins, draws, losses, appointed_at, active
                ) VALUES (?, ?, ?, ?, 'SIMULATED', ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, 1)
                """,
                (
                    user_id,
                    slot,
                    destination_id,
                    source_coach["coach_id"],
                    source_coach["skills_json"],
                    source_coach["traits_json"],
                    source_coach["experience"],
                    source_coach["reputation"],
                    source_coach["matches_managed"],
                    source_coach["wins"],
                    source_coach["draws"],
                    source_coach["losses"],
                    as_of_date,
                ),
            )
            source_name = club_names[source_id]
            destination_name = club_names[destination_id]
            payload = {
                "coach_id": source_coach["coach_id"],
                "from_club_id": source_id,
                "from_club_name": source_name,
                "to_club_id": destination_id,
                "to_club_name": destination_name,
                "origin": "SIMULATED",
                "reason": "AMBITIOUS_COACH_MOVES_TO_CLUB_IN_CRISIS",
            }
            connection.execute(
                """
                INSERT INTO career_events (
                    id, user_id, slot, idempotency_key, event_type,
                    occurred_at, actor_id, payload_json, reason_codes_json
                ) VALUES (?, ?, ?, ?, 'AI_COACH_MOVED', ?, ?, ?, ?)
                ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
                """,
                (
                    str(uuid.uuid4()),
                    user_id,
                    slot,
                    f"coach-move:{source_coach['coach_id']}:{as_of_date}",
                    f"{as_of_date}T12:00:00Z",
                    source_coach["coach_id"],
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    json.dumps(["SIMULATED_WORLD", "AI_COACH_MOBILITY"]),
                ),
            )
            self._append_world_news(
                connection,
                user_id,
                slot,
                f"coach-move:{source_coach['coach_id']}:{as_of_date}",
                as_of_date,
                (
                    f"O técnico simulado deixou o {source_name} e assumiu "
                    f"o comando do {destination_name}, que busca reagir à crise."
                ),
                "movimentação de técnicos",
                None,
                payload,
            )
            return payload
        return None

    def _simulate_agent_player_offer(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        season_id: str,
        controlled_club_id: str,
        simulation_seed: str,
        as_of_date: str,
    ) -> dict[str, Any] | None:
        if stable_number(
            simulation_seed, f"agent-offer-chance:{as_of_date}", 100
        ) >= 15:
            return None
        rosters, club_names = self._world_rosters(
            connection, user_id, slot, season_id, as_of_date
        )
        candidates = [
            player
            for club_id, roster in rosters.items()
            if club_id != controlled_club_id
            for player in roster
            if player.get("age") is not None
            and 17 <= player["age"] <= 34
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda player: player["player_id"])
        index = stable_number(
            simulation_seed, f"agent-offer-player:{as_of_date}", len(candidates)
        )
        player = candidates[index]
        payload = {
            "player_id": player["player_id"],
            "player_name": player["player_name"],
            "age": player["age"],
            "club_id": controlled_club_id,
            "club_name": club_names.get(controlled_club_id, controlled_club_id),
            "current_club_id": player["club_id"],
            "current_club_name": player["club_name"],
            "origin": "SIMULATED",
            "action_required": False,
            "disclaimer": (
                "Contato fictício de empresário; não confirma disponibilidade, "
                "interesse contratual nem abre uma negociação."
            ),
        }
        self._append_world_news(
            connection,
            user_id,
            slot,
            f"agent-offer:{as_of_date}:{player['player_id']}",
            as_of_date,
            render_world_news(
                "agent_offers",
                1,
                {
                    "jogador": player["player_name"],
                    "clube": payload["club_name"],
                    "idade": player["age"],
                },
            ),
            "empresário oferecendo jogador",
            "agent_offers:1",
            payload,
        )
        return payload

    def _process_living_world_day(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        season_id: str | None,
        controlled_club_id: str,
        simulation_seed: str,
        as_of_date: str,
    ) -> None:
        if season_id is None:
            return
        self._process_due_loan_returns(
            connection, user_id, slot, as_of_date
        )
        if date.fromisoformat(as_of_date).day != 1:
            return
        tick = connection.execute(
            """
            INSERT OR IGNORE INTO career_world_ticks (
                user_id, slot, occurred_on
            ) VALUES (?, ?, ?)
            """,
            (user_id, slot, as_of_date),
        )
        if tick.rowcount == 0:
            return
        self._record_loan_monthly_reports(
            connection, user_id, slot, as_of_date
        )
        self._refresh_world_market_values(
            connection,
            user_id,
            slot,
            season_id,
            simulation_seed,
            as_of_date,
        )
        current_date = date.fromisoformat(as_of_date)
        if current_date.month == 1:
            self._generate_world_youth(
                connection,
                user_id,
                slot,
                season_id,
                controlled_club_id,
                simulation_seed,
                as_of_date,
            )
        if current_date.month in {1, 7}:
            self._simulate_ai_transfer(
                connection,
                user_id,
                slot,
                season_id,
                controlled_club_id,
                simulation_seed,
                as_of_date,
            )
            self._simulate_ai_swap(
                connection,
                user_id,
                slot,
                season_id,
                controlled_club_id,
                simulation_seed,
                as_of_date,
            )
        if current_date.month == 7:
            self._simulate_ai_coach_move(
                connection,
                user_id,
                slot,
                season_id,
                controlled_club_id,
                simulation_seed,
                as_of_date,
            )
        self._simulate_agent_player_offer(
            connection,
            user_id,
            slot,
            season_id,
            controlled_club_id,
            simulation_seed,
            as_of_date,
        )

    def get_market_simulation_seed(self, user_id: str, slot: int) -> str:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT simulation_seed FROM saves
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
        if save is None:
            raise StoreError(404, "Save não encontrado.")
        return save["simulation_seed"]

    @staticmethod
    def _contract_months_remaining(
        contract_end_date: str | None, as_of_date: str
    ) -> int | None:
        if contract_end_date is None:
            return None
        try:
            end_date = date.fromisoformat(contract_end_date)
            current_date = date.fromisoformat(as_of_date)
        except (TypeError, ValueError):
            return None
        months = (end_date.year - current_date.year) * 12 + (
            end_date.month - current_date.month
        )
        if end_date.day < current_date.day:
            months -= 1
        return max(0, months)

    def _refresh_player_market_value(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        player_id: str,
        simulation_seed: str,
        season_id: str,
        as_of_date: str,
        ease_toward_fair_value: bool,
        player_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        context = player_context or {}
        youth = connection.execute(
            """
            SELECT age, potential, technical_rating, discovered_on
            FROM career_world_youth
            WHERE user_id = ? AND slot = ? AND player_id = ?
            """,
            (user_id, slot, player_id),
        ).fetchone()
        age = (
            youth["age"]
            + date.fromisoformat(as_of_date).year
            - date.fromisoformat(youth["discovered_on"]).year
            if youth
            else context.get("age")
        )
        potential = youth["potential"] if youth else context.get("potential")
        if youth is not None:
            technical_rating = youth["technical_rating"]
        else:
            ratings, _ = self._technical_ratings(
                connection, player_id, simulation_seed, as_of_date
            )
            technical_rating = sum(
                ratings[skill] for skill in MatchEngine.TECHNICAL_SKILLS
            ) / len(MatchEngine.TECHNICAL_SKILLS)
        contract_end = context.get("contract_end_date")
        if contract_end is None:
            membership = connection.execute(
                """
                SELECT contract_end_date FROM squad_memberships
                WHERE season_id = ? AND player_id = ?
                    AND valid_from <= ?
                    AND (valid_to IS NULL OR valid_to >= ?)
                ORDER BY source_date DESC, valid_from DESC
                LIMIT 1
                """,
                (season_id, player_id, as_of_date, as_of_date),
            ).fetchone()
            contract_end = membership["contract_end_date"] if membership else None
        contract_months = self._contract_months_remaining(
            contract_end, as_of_date
        )
        career = connection.execute(
            """
            SELECT recent_form FROM career_player_careers
            WHERE user_id = ? AND slot = ? AND player_id = ?
            """,
            (user_id, slot, player_id),
        ).fetchone()
        form = float(career["recent_form"]) if career else 50.0
        conditions = connection.execute(
            """
            SELECT injury_type, injury_return_date, long_term_rating_penalty
            FROM career_player_conditions
            WHERE user_id = ? AND slot = ? AND player_id = ?
            """,
            (user_id, slot, player_id),
        ).fetchone()
        injury_penalty = (
            float(conditions["long_term_rating_penalty"])
            if conditions
            else 0.0
        )
        if (
            conditions
            and conditions["injury_return_date"] is not None
            and conditions["injury_return_date"] > as_of_date
        ):
            injury_penalty = max(
                injury_penalty,
                0.18 if conditions["injury_type"] == "LCA" else 0.06,
            )
        fair_value = estimate_market_value_millions(
            technical_rating,
            age,
            contract_months,
            potential,
            form,
            injury_penalty,
        )
        existing = connection.execute(
            """
            SELECT market_value_millions, initial_value_millions
            FROM career_player_market_values
            WHERE user_id = ? AND slot = ? AND player_id = ?
            """,
            (user_id, slot, player_id),
        ).fetchone()
        if existing is None:
            current_value = fair_value
            initial_value = fair_value
            change_percent = 0.0
            connection.execute(
                """
                INSERT INTO career_player_market_values (
                    user_id, slot, player_id, market_value_millions,
                    initial_value_millions, change_percent, reviewed_on, origin
                ) VALUES (?, ?, ?, ?, ?, 0, ?, 'SIMULATED')
                """,
                (
                    user_id,
                    slot,
                    player_id,
                    current_value,
                    initial_value,
                    as_of_date,
                ),
            )
        else:
            initial_value = existing["initial_value_millions"]
            current_value = float(existing["market_value_millions"])
            if ease_toward_fair_value:
                current_value = round(
                    max(0.05, current_value * 0.7 + fair_value * 0.3), 2
                )
                change_percent = round(
                    (current_value - initial_value) / initial_value * 100
                    if initial_value
                    else 0.0,
                    1,
                )
                connection.execute(
                    """
                    UPDATE career_player_market_values
                    SET market_value_millions = ?, change_percent = ?,
                        reviewed_on = ?, origin = 'SIMULATED'
                    WHERE user_id = ? AND slot = ? AND player_id = ?
                    """,
                    (
                        current_value,
                        change_percent,
                        as_of_date,
                        user_id,
                        slot,
                        player_id,
                    ),
                )
            else:
                change_percent = round(
                    (current_value - initial_value) / initial_value * 100
                    if initial_value
                    else 0.0,
                    1,
                )
        return {
            "market_value_millions": round(current_value, 2),
            "change_percent": change_percent,
            "currency": "BRL",
            "origin": "SIMULATED",
            "reviewed_on": as_of_date,
        }

    def get_player_market_values(
        self,
        user_id: str,
        slot: int,
        players: list[dict[str, Any]],
        as_of_date: str,
    ) -> dict[str, dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if (
            not isinstance(players, list)
            or len(players) > 200
            or any(
                not isinstance(player, dict)
                or not isinstance(player.get("player_id"), str)
                or not player["player_id"]
                for player in players
            )
        ):
            raise StoreError(400, "Lista de atletas inválida para avaliar valores.")
        if not isinstance(as_of_date, str):
            raise StoreError(400, "Data da avaliação de mercado inválida.")
        try:
            if date.fromisoformat(as_of_date).isoformat() != as_of_date:
                raise ValueError
        except ValueError as error:
            raise StoreError(400, "Data da avaliação de mercado inválida.") from error
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                """
                SELECT simulation_seed, catalog_season_id FROM saves
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            if not save["catalog_season_id"]:
                raise StoreError(409, "Valores simulados exigem elenco importado.")
            values = {}
            for player in players:
                player_id = player["player_id"]
                values[player_id] = self._refresh_player_market_value(
                    connection,
                    user_id,
                    slot,
                    player_id,
                    save["simulation_seed"],
                    save["catalog_season_id"],
                    as_of_date,
                    False,
                    player,
                )
        return values

    def propose_market_transfer(
        self,
        user_id: str,
        slot: int,
        target_player_id: str,
        offered_player_id: str | None,
        cash_offer_millions: float,
        idempotency_key: str,
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if (
            not isinstance(target_player_id, str)
            or not target_player_id
            or (
                offered_player_id is not None
                and (
                    not isinstance(offered_player_id, str)
                    or not offered_player_id
                    or offered_player_id == target_player_id
                )
            )
            or isinstance(cash_offer_millions, bool)
            or not isinstance(cash_offer_millions, (int, float))
            or not math.isfinite(cash_offer_millions)
            or not 0 <= cash_offer_millions <= 500
            or (offered_player_id is None and cash_offer_millions == 0)
            or not isinstance(idempotency_key, str)
            or not idempotency_key.strip()
            or len(idempotency_key) > 120
        ):
            raise StoreError(400, "Composição da proposta inválida.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                """
                SELECT club_id, catalog_season_id, simulation_seed,
                    season_start, current_day
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            if not save["catalog_season_id"]:
                raise StoreError(409, "Propostas exigem elencos importados.")
            proposal_key = f"market-offer:{idempotency_key}"
            existing = connection.execute(
                """
                SELECT payload_json FROM career_events
                WHERE user_id = ? AND slot = ? AND idempotency_key = ?
                """,
                (user_id, slot, proposal_key),
            ).fetchone()
            if existing:
                return {**json.loads(existing["payload_json"]), "duplicate": True}
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            ).isoformat()
            rosters, club_names = self._world_rosters(
                connection,
                user_id,
                slot,
                save["catalog_season_id"],
                current_date,
            )
            player_locations = {
                player["player_id"]: player
                for roster in rosters.values()
                for player in roster
            }
            target = player_locations.get(target_player_id)
            outgoing = (
                player_locations.get(offered_player_id)
                if offered_player_id is not None
                else None
            )
            if target is None or target["club_id"] == save["club_id"]:
                raise StoreError(404, "O atleta alvo não está em outro elenco ativo.")
            if offered_player_id is not None and (
                outgoing is None or outgoing["club_id"] != save["club_id"]
            ):
                raise StoreError(400, "O atleta oferecido não pertence ao seu elenco.")
            if outgoing is not None:
                own_roster = rosters.get(save["club_id"], [])
                if len(own_roster) <= MatchEngine.STARTING_PLAYERS:
                    raise StoreError(
                        409,
                        "A proposta deixaria seu elenco com menos de 11 atletas.",
                    )
                availability = connection.execute(
                    """
                    SELECT
                        (SELECT injury_type FROM career_player_conditions
                         WHERE user_id = ? AND slot = ? AND player_id = ?
                         LIMIT 1) AS injury_type,
                        (SELECT injury_return_date
                         FROM career_player_conditions
                         WHERE user_id = ? AND slot = ? AND player_id = ?
                         LIMIT 1) AS injury_return_date,
                        (SELECT retired_at FROM career_player_careers
                         WHERE user_id = ? AND slot = ? AND player_id = ?
                         LIMIT 1) AS retired_at,
                        (SELECT loan_id FROM career_world_loans
                         WHERE user_id = ? AND slot = ? AND player_id = ?
                            AND status = 'ACTIVE'
                         LIMIT 1) AS loan_id
                    """,
                    (
                        user_id, slot, offered_player_id,
                        user_id, slot, offered_player_id,
                        user_id, slot, offered_player_id,
                        user_id, slot, offered_player_id,
                    ),
                ).fetchone()
                if availability and (
                    (
                        availability["injury_type"]
                        and availability["injury_return_date"] is not None
                        and availability["injury_return_date"] > current_date
                    )
                    or availability["retired_at"] is not None
                    or availability["loan_id"] is not None
                ):
                    raise StoreError(
                        409,
                        "Atletas lesionados, aposentados ou emprestados não podem ser oferecidos.",
                    )
            moving_player_ids = [target_player_id]
            if offered_player_id is not None:
                moving_player_ids.append(offered_player_id)
            placeholders = ",".join("?" for _ in moving_player_ids)
            already_moved = connection.execute(
                f"""
                SELECT 1 FROM career_world_transfers
                WHERE user_id = ? AND slot = ? AND season_id = ?
                    AND transfer_date = ? AND player_id IN ({placeholders})
                LIMIT 1
                """,
                (
                    user_id,
                    slot,
                    save["catalog_season_id"],
                    current_date,
                    *moving_player_ids,
                ),
            ).fetchone()
            if already_moved:
                raise StoreError(
                    409,
                    "Um dos atletas já teve uma movimentação nesta data.",
                )
            target_value = self._refresh_player_market_value(
                connection,
                user_id,
                slot,
                target_player_id,
                save["simulation_seed"],
                save["catalog_season_id"],
                current_date,
                False,
                target,
            )["market_value_millions"]
            outgoing_value = (
                self._refresh_player_market_value(
                    connection,
                    user_id,
                    slot,
                    offered_player_id,
                    save["simulation_seed"],
                    save["catalog_season_id"],
                    current_date,
                    False,
                    outgoing,
                )["market_value_millions"]
                if outgoing is not None
                else 0.0
            )
            target_squad = rosters.get(target["club_id"], [])
            target_depth = sum(
                player["position"] == target["position"]
                for player in target_squad
                if target["position"]
            )
            retention_factor = (
                1.18 if target_depth <= 1
                else 1.05 if target_depth == 2
                else 0.94
            )
            replacement_bonus = (
                0.08
                if outgoing is not None
                and outgoing["position"]
                and outgoing["position"] == target["position"]
                else 0.0
            )
            package_value = (
                float(cash_offer_millions)
                + outgoing_value * (1 + replacement_bonus)
            )
            required_value = target_value * retention_factor
            value_ratio = package_value / max(0.05, required_value)
            interest_seed = save["simulation_seed"]
            player_rating_cache: dict[str, float] = {}

            def technical_rating(player: dict[str, Any]) -> float:
                cached = player_rating_cache.get(player["player_id"])
                if cached is not None:
                    return cached
                ratings, _ = self._technical_ratings(
                    connection,
                    player["player_id"],
                    interest_seed,
                    current_date,
                )
                rating = sum(
                    ratings[skill] for skill in MatchEngine.TECHNICAL_SKILLS
                ) / len(MatchEngine.TECHNICAL_SKILLS)
                player_rating_cache[player["player_id"]] = rating
                return rating

            def club_strength(club_id: str) -> float:
                members = rosters.get(club_id, [])
                if not members:
                    return 50.0
                return sum(technical_rating(member) for member in members) / len(members)

            target_position = (target.get("position") or "").casefold()
            destination_squad = rosters.get(save["club_id"], [])
            destination_strength = club_strength(save["club_id"])
            current_strength = club_strength(target["club_id"])
            target_rating = technical_rating(target)

            def relative_quality(
                destination_value: float | None,
                current_value: float | None,
            ) -> float | None:
                if destination_value is None or current_value is None:
                    return None
                return max(
                    0.0,
                    min(1.0, 0.5 + (destination_value - current_value) / 100),
                )

            relationship_affinities = {
                key: max(
                    0.0,
                    min(
                        1.0,
                        0.5
                        + (
                            simulated_club_affinity(
                                interest_seed, target_player_id,
                                save["club_id"], key,
                            )
                            - simulated_club_affinity(
                                interest_seed, target_player_id,
                                target["club_id"], key,
                            )
                        ) / 2,
                    ),
                )
                for key in ("friendship", "coach_relationship", "favorite_club")
            }
            destination_position_count = sum(
                (member.get("position") or "").casefold() == target_position
                for member in destination_squad
            )
            current_position_count = sum(
                (member.get("position") or "").casefold() == target_position
                for member in target_squad
            )
            estimated_project = relative_quality(
                destination_strength, current_strength
            )
            market_factors = {
                "salary_benefits": None,
                "star_teammates": relative_quality(
                    destination_strength, target_rating
                ),
                **relationship_affinities,
                "sporting_project": estimated_project,
                "prestige": relative_quality(
                    destination_strength, current_strength
                ),
                "international_competitions": None,
                "title_prospects": estimated_project,
                "career_stage": (
                    max(
                        0.0,
                        min(
                            1.0,
                            0.5
                            + (
                                current_position_count
                                - destination_position_count
                            ) / 6,
                        ),
                    )
                    if target.get("age") is not None
                    and target["age"] <= 21
                    else estimated_project
                ),
            }
            market_factor_origins = {
                key: (
                    "SIMULATED" if value is not None else "UNAVAILABLE"
                )
                for key, value in market_factors.items()
            }
            player_interest = evaluate_player_interest(
                player_market_preferences(
                    interest_seed,
                    target_player_id,
                    age=target.get("age"),
                ),
                destination_strength,
                current_strength,
                destination_position_count,
                current_position_count,
                age=target.get("age"),
                market_factors=market_factors,
                market_factor_origins=market_factor_origins,
            )
            openness = (
                stable_number(
                    save["simulation_seed"],
                    f"market-player-openness:{target_player_id}",
                    21,
                )
                - 10
            )
            depth_bonus = min(12, max(0, target_depth - 2) * 4)
            acceptance_score = max(
                5,
                min(
                    95,
                    round(35 + max(0, value_ratio - 0.75) * 65
                        + depth_bonus + openness),
                ),
            )
            accepted = (
                value_ratio >= 0.75
                and stable_number(
                    save["simulation_seed"],
                    f"market-offer-decision:{idempotency_key}",
                    100,
                ) < acceptance_score
            )
            accepted_by_club = accepted
            accepted_by_player = player_interest["status"] != "DESAFIADOR"
            accepted = accepted_by_club and accepted_by_player
            proposal_status = (
                "ACCEPTED"
                if accepted
                else "PLAYER_DECLINED"
                if accepted_by_club and not accepted_by_player
                else "REJECTED"
            )
            proposal_id = str(uuid.uuid4())
            payload = {
                "title": f"Proposta por {target['player_name']}",
                "proposal_id": proposal_id,
                "target_player_id": target_player_id,
                "target_player_name": target["player_name"],
                "target_club_id": target["club_id"],
                "target_club_name": target["club_name"],
                "offered_player_id": offered_player_id,
                "offered_player_name": (
                    outgoing["player_name"] if outgoing is not None else None
                ),
                "cash_offer_millions": round(float(cash_offer_millions), 2),
                "target_value_millions": target_value,
                "offered_player_value_millions": outgoing_value,
                "package_value_millions": round(package_value, 2),
                "status": proposal_status,
                "description": (
                    "O clube aceitou a proposta; os elencos serão atualizados."
                    if accepted
                    else "O clube vendedor aceitou o pacote, mas o atleta não demonstrou interesse suficiente."
                    if proposal_status == "PLAYER_DECLINED"
                    else "O clube recusou a proposta após avaliar o pacote e a necessidade do elenco."
                ),
                "player_interest": {
                    "status": player_interest["status"],
                    "confidence": player_interest["confidence"],
                    "factors": player_interest["factors"],
                    "factor_details": player_interest["factor_details"],
                    "limitations": player_interest["limitations"],
                },
                "player_acceptance_basis": "SIMULATED",
                "cash_effect": False,
                "origin": "SIMULATED",
                "disclaimer": (
                    "A decisão usa valores e necessidades simulados. A oferta "
                    "em dinheiro não é debitada: o save ainda não possui caixa "
                    "ou orçamento transferível confiável. O aceite do atleta é "
                    "uma estimativa sem proposta salarial e não representa consentimento real."
                ),
            }
            if accepted:
                transfers = [
                    (
                        target,
                        save["club_id"],
                        club_names.get(save["club_id"], save["club_id"]),
                        float(cash_offer_millions),
                    )
                ]
                if outgoing is not None:
                    transfers.append(
                        (
                            outgoing,
                            target["club_id"],
                            target["club_name"],
                            0.0,
                        )
                    )
                for player, destination_id, destination_name, fee in transfers:
                    connection.execute(
                        """
                        INSERT INTO career_world_transfers (
                            user_id, slot, season_id, player_id, player_name,
                            from_club_id, from_club_name, to_club_id, to_club_name,
                            transfer_date, estimated_fee_millions, transfer_type
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PERMANENT')
                        """,
                        (
                            user_id,
                            slot,
                            save["catalog_season_id"],
                            player["player_id"],
                            player["player_name"],
                            player["club_id"],
                            player["club_name"],
                            destination_id,
                            destination_name,
                            current_date,
                            fee,
                        ),
                    )
                    self._replace_player_in_future_fixtures(
                        connection,
                        user_id,
                        slot,
                        player["player_id"],
                        player["club_id"],
                        destination_id,
                        current_date,
                    )
            connection.execute(
                """
                INSERT INTO career_events (
                    id, user_id, slot, idempotency_key, event_type,
                    occurred_at, payload_json, reason_codes_json
                ) VALUES (?, ?, ?, ?, 'TRANSFER_PROPOSAL', ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    user_id,
                    slot,
                    proposal_key,
                    f"{current_date}T12:00:00Z",
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(
                        ["SIMULATED_MARKET_DECISION", payload["status"]],
                        ensure_ascii=False,
                    ),
                ),
            )
            self._append_world_news(
                connection,
                user_id,
                slot,
                f"{proposal_key}:news",
                current_date,
                (
                    f"📨 PROPOSTA {payload['status']}! "
                    f"{target['player_name']} pelo "
                    f"{target['club_name']}: pacote estimado em R$ "
                    f"{self._format_transfer_value(package_value)} milhões."
                ),
                "proposta do clube",
                None,
                payload,
            )
        return payload

    def apply_world_transfer_overrides(
        self,
        user_id: str,
        slot: int,
        season_id: str,
        as_of_date: str,
        players: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(players, list) or any(
            not isinstance(player, dict)
            or not isinstance(player.get("player_id"), str)
            for player in players
        ):
            raise StoreError(400, "Lista de atletas inválida para atualizar elencos.")
        try:
            if date.fromisoformat(as_of_date).isoformat() != as_of_date:
                raise ValueError
        except (TypeError, ValueError) as error:
            raise StoreError(400, "Data da avaliação de mercado inválida.") from error
        player_ids = {player["player_id"] for player in players}
        if not player_ids:
            return []
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT club_id, catalog_season_id FROM saves
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            if save["catalog_season_id"] != season_id:
                raise StoreError(409, "A temporada não pertence a esta carreira.")
            placeholders = ",".join("?" for _ in player_ids)
            rows = connection.execute(
                f"""
                SELECT transfers.player_id, transfers.to_club_id,
                    transfers.to_club_name, transfers.transfer_type,
                    transfers.loan_end_date
                FROM career_world_transfers AS transfers
                WHERE transfers.user_id = ? AND transfers.slot = ?
                    AND transfers.season_id = ? AND transfers.transfer_date <= ?
                    AND (transfers.transfer_type != 'LOAN'
                        OR transfers.loan_end_date >= ?)
                    AND transfers.player_id IN ({placeholders})
                    AND transfers.transfer_date = (
                        SELECT MAX(latest.transfer_date)
                        FROM career_world_transfers AS latest
                        WHERE latest.user_id = transfers.user_id
                            AND latest.slot = transfers.slot
                            AND latest.season_id = transfers.season_id
                            AND latest.player_id = transfers.player_id
                            AND latest.transfer_date <= ?
                            AND (latest.transfer_type != 'LOAN'
                                OR latest.loan_end_date >= ?)
                    )
                """,
                (
                    user_id,
                    slot,
                    season_id,
                    as_of_date,
                    as_of_date,
                    *sorted(player_ids),
                    as_of_date,
                    as_of_date,
                ),
            ).fetchall()
        destinations = {
            row["player_id"]: {
                "club_id": row["to_club_id"],
                "club_name": row["to_club_name"],
                "loaned": (
                    row["transfer_type"] == "LOAN"
                    and row["loan_end_date"] is not None
                    and row["loan_end_date"] >= as_of_date
                ),
            }
            for row in rows
        }
        updated = []
        for player in players:
            destination = destinations.get(player["player_id"])
            if destination is None:
                updated.append(player)
            elif destination["loaned"]:
                continue
            elif destination["club_id"] != save["club_id"]:
                updated.append({**player, **destination})
        return updated

    def get_world_youth_market_candidates(
        self, user_id: str, slot: int, as_of_date: str
    ) -> list[dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT club_id, catalog_season_id, simulation_seed
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            if not save["catalog_season_id"]:
                return []
            rows = connection.execute(
                """
                SELECT youth.player_id, youth.player_name, youth.position,
                    youth.age, youth.potential, youth.technical_rating,
                    youth.discovered_on,
                    COALESCE(transfer.to_club_id, youth.club_id) AS club_id,
                    COALESCE(destination.name, original.name) AS club_name
                FROM career_world_youth AS youth
                LEFT JOIN career_world_transfers AS transfer
                    ON transfer.user_id = youth.user_id
                    AND transfer.slot = youth.slot
                    AND transfer.season_id = youth.season_id
                    AND transfer.player_id = youth.player_id
                    AND transfer.transfer_date = (
                        SELECT MAX(latest.transfer_date)
                        FROM career_world_transfers AS latest
                        WHERE latest.user_id = youth.user_id
                            AND latest.slot = youth.slot
                            AND latest.season_id = youth.season_id
                            AND latest.player_id = youth.player_id
                            AND latest.transfer_date <= ?
                            AND (latest.transfer_type != 'LOAN'
                                OR latest.loan_end_date >= ?)
                    )
                LEFT JOIN world_entities AS original
                    ON original.id = youth.club_id
                LEFT JOIN world_entities AS destination
                    ON destination.id = transfer.to_club_id
                WHERE youth.user_id = ? AND youth.slot = ?
                    AND youth.season_id = ?
                    AND youth.discovered_on <= ?
                    AND COALESCE(transfer.to_club_id, youth.club_id) != ?
                ORDER BY youth.player_name
                """,
                (
                    as_of_date,
                    as_of_date,
                    user_id,
                    slot,
                    save["catalog_season_id"],
                    as_of_date,
                    save["club_id"],
                ),
            ).fetchall()
            candidates = [
                {
                    "player_id": row["player_id"],
                    "player_name": row["player_name"],
                    "club_id": row["club_id"],
                    "club_name": row["club_name"] or row["club_id"],
                    "position": row["position"],
                    "contract_start_date": None,
                    "contract_end_date": None,
                    "source": "Academia gerada pela carreira",
                    "license": "SIMULATED",
                    "source_date": row["discovered_on"],
                    "age": row["age"]
                    + date.fromisoformat(as_of_date).year
                    - date.fromisoformat(row["discovered_on"]).year,
                    "potential": row["potential"],
                }
                for row in rows
            ]
            values = {
                candidate["player_id"]: self._refresh_player_market_value(
                    connection,
                    user_id,
                    slot,
                    candidate["player_id"],
                    save["simulation_seed"],
                    save["catalog_season_id"],
                    as_of_date,
                    False,
                    candidate,
                )
                for candidate in candidates
            }
        return [
            {
                **{
                    key: value
                    for key, value in candidate.items()
                    if key != "potential"
                },
                **values[candidate["player_id"]],
            }
            for candidate in candidates
        ]

    def get_living_world_snapshot(
        self, user_id: str, slot: int
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT club_id, catalog_season_id, simulation_seed,
                    season_start, current_day
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            if not save["catalog_season_id"]:
                return {
                    "available": False,
                    "reason": "O mundo vivo exige uma temporada importada.",
                    "news": [],
                    "club_phases": [],
                    "transfers": [],
                    "swaps": [],
                    "youth": [],
                    "ai_coaches": [],
                    "market_values": {},
                }
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            ).isoformat()
            season_id = save["catalog_season_id"]
            news = [
                {
                    **json.loads(row["payload_json"]),
                    "occurred_at": row["occurred_at"],
                }
                for row in connection.execute(
                    """
                    SELECT payload_json, occurred_at FROM career_events
                    WHERE user_id = ? AND slot = ? AND event_type = 'WORLD_NEWS'
                    ORDER BY occurred_at DESC, id DESC
                    LIMIT 12
                    """,
                    (user_id, slot),
                ).fetchall()
            ]
            phases = [
                {
                    "club_id": row["club_id"],
                    "club_name": row["club_name"],
                    "phase": row["phase"],
                    "momentum": round(row["momentum"], 1),
                    "financial_health": round(row["financial_health"], 1),
                    "financial_health_origin": "SIMULATED",
                    "recent_results": json.loads(row["recent_results_json"]),
                    "updated_on": row["updated_on"],
                }
                for row in connection.execute(
                    """
                    SELECT states.club_id, clubs.name AS club_name,
                        states.phase, states.momentum, states.financial_health,
                        states.recent_results_json, states.updated_on
                    FROM career_world_club_states AS states
                    LEFT JOIN world_entities AS clubs
                        ON clubs.id = states.club_id
                    JOIN season_clubs
                        ON season_clubs.season_id = ?
                        AND season_clubs.club_id = states.club_id
                    WHERE states.user_id = ? AND states.slot = ?
                    ORDER BY CASE states.phase
                        WHEN 'CRISIS' THEN 0 WHEN 'PEAK' THEN 1 ELSE 2 END,
                        states.momentum DESC, clubs.name
                    LIMIT 12
                    """,
                    (season_id, user_id, slot),
                ).fetchall()
            ]
            transfers = [
                {
                    "player_id": row["player_id"],
                    "player_name": row["player_name"],
                    "from_club_id": row["from_club_id"],
                    "from_club_name": row["from_club_name"],
                    "to_club_id": row["to_club_id"],
                    "to_club_name": row["to_club_name"],
                    "transfer_date": row["transfer_date"],
                    "estimated_fee_millions": row["estimated_fee_millions"],
                    "transfer_type": row["transfer_type"],
                    "origin": "SIMULATED",
                }
                for row in connection.execute(
                    """
                    SELECT player_id, player_name, from_club_id,
                        from_club_name, to_club_id, to_club_name,
                        transfer_date, estimated_fee_millions, transfer_type
                    FROM career_world_transfers
                    WHERE user_id = ? AND slot = ? AND season_id = ?
                    ORDER BY transfer_date DESC, player_name
                    LIMIT 10
                    """,
                    (user_id, slot, season_id),
                ).fetchall()
            ]
            youth = [
                {
                    "player_id": row["player_id"],
                    "player_name": row["player_name"],
                    "club_id": row["club_id"],
                    "club_name": row["club_name"],
                    "position": row["position"],
                    "age": row["age"]
                    + date.fromisoformat(current_date).year
                    - date.fromisoformat(row["discovered_on"]).year,
                    "discovered_on": row["discovered_on"],
                    "origin": "SIMULATED",
                }
                for row in connection.execute(
                    """
                    SELECT youth.player_id, youth.player_name,
                        youth.position, youth.age, youth.discovered_on,
                        COALESCE(transfer.to_club_id, youth.club_id) AS club_id,
                        COALESCE(destination.name, original.name) AS club_name
                    FROM career_world_youth AS youth
                    LEFT JOIN career_world_transfers AS transfer
                        ON transfer.user_id = youth.user_id
                        AND transfer.slot = youth.slot
                        AND transfer.season_id = youth.season_id
                        AND transfer.player_id = youth.player_id
                        AND transfer.transfer_date = (
                            SELECT MAX(latest.transfer_date)
                            FROM career_world_transfers AS latest
                            WHERE latest.user_id = youth.user_id
                                AND latest.slot = youth.slot
                                AND latest.season_id = youth.season_id
                                AND latest.player_id = youth.player_id
                                AND latest.transfer_date <= ?
                                AND (latest.transfer_type != 'LOAN'
                                    OR latest.loan_end_date >= ?)
                        )
                    LEFT JOIN world_entities AS original
                        ON original.id = youth.club_id
                    LEFT JOIN world_entities AS destination
                        ON destination.id = transfer.to_club_id
                    WHERE youth.user_id = ? AND youth.slot = ?
                        AND youth.season_id = ? AND youth.discovered_on <= ?
                        AND COALESCE(transfer.to_club_id, youth.club_id) != ?
                    ORDER BY youth.discovered_on DESC, youth.player_name
                    LIMIT 12
                    """,
                    (
                        current_date,
                        current_date,
                        user_id,
                        slot,
                        season_id,
                        current_date,
                        save["club_id"],
                    ),
                ).fetchall()
            ]
            coaches = [
                {
                    "club_id": row["club_id"],
                    "club_name": row["club_name"],
                    "coach_id": row["coach_id"],
                    "reputation": row["reputation"],
                    "matches_managed": row["matches_managed"],
                    "traits": json.loads(row["traits_json"]),
                    "record": {
                        "wins": row["wins"],
                        "draws": row["draws"],
                        "losses": row["losses"],
                    },
                    "origin": "SIMULATED",
                }
                for row in connection.execute(
                    """
                    SELECT coaches.club_id, clubs.name AS club_name,
                        coaches.coach_id, coaches.reputation,
                        coaches.matches_managed, coaches.traits_json,
                        coaches.wins, coaches.draws, coaches.losses
                    FROM career_club_coaches AS coaches
                    JOIN season_clubs
                        ON season_clubs.season_id = ?
                        AND season_clubs.club_id = coaches.club_id
                    LEFT JOIN world_entities AS clubs
                        ON clubs.id = coaches.club_id
                    WHERE coaches.user_id = ? AND coaches.slot = ?
                        AND coaches.club_id != ?
                    ORDER BY coaches.reputation DESC, clubs.name
                    LIMIT 12
                    """,
                    (season_id, user_id, slot, save["club_id"]),
                ).fetchall()
            ]
            swaps = [
                {
                    "deal_id": row["deal_id"],
                    "completed_on": row["completed_on"],
                    "player_a_id": row["player_a_id"],
                    "player_a_name": row["player_a_name"],
                    "club_a_id": row["club_a_id"],
                    "club_a_name": row["club_a_name"],
                    "player_b_id": row["player_b_id"],
                    "player_b_name": row["player_b_name"],
                    "club_b_id": row["club_b_id"],
                    "club_b_name": row["club_b_name"],
                    "balance_payment_millions": row["balance_payment_millions"],
                    "values": json.loads(row["values_json"]),
                    "origin": "SIMULATED",
                }
                for row in connection.execute(
                    """
                    SELECT deals.deal_id, deals.completed_on,
                        deals.player_a_id, deals.player_a_name,
                        deals.club_a_id, club_a.name AS club_a_name,
                        deals.player_b_id, deals.player_b_name,
                        deals.club_b_id, club_b.name AS club_b_name,
                        deals.balance_payment_millions, deals.values_json
                    FROM career_world_swap_deals AS deals
                    LEFT JOIN world_entities AS club_a
                        ON club_a.id = deals.club_a_id
                    LEFT JOIN world_entities AS club_b
                        ON club_b.id = deals.club_b_id
                    WHERE deals.user_id = ? AND deals.slot = ?
                        AND deals.season_id = ?
                    ORDER BY deals.completed_on DESC
                    LIMIT 10
                    """,
                    (user_id, slot, season_id),
                ).fetchall()
            ]
            rosters, _ = self._world_rosters(
                connection, user_id, slot, season_id, current_date
            )
            own_player_ids = {
                player["player_id"]
                for player in rosters.get(save["club_id"], [])
            }
            market_values = {
                row["player_id"]: {
                    "market_value_millions": row["market_value_millions"],
                    "change_percent": row["change_percent"],
                    "currency": "BRL",
                    "origin": "SIMULATED",
                }
                for row in connection.execute(
                    """
                    SELECT market_values.player_id,
                        market_values.market_value_millions,
                        market_values.change_percent
                    FROM career_player_market_values AS market_values
                    WHERE market_values.user_id = ? AND market_values.slot = ?
                    """,
                    (user_id, slot),
                ).fetchall()
                if row["player_id"] in own_player_ids
            }
        return {
            "available": True,
            "current_date": current_date,
            "news": news,
            "club_phases": phases,
            "transfers": transfers,
            "swaps": swaps,
            "youth": youth,
            "ai_coaches": coaches,
            "market_values": market_values,
            "disclaimer": (
                "Notícias, valores, fases, transferências e técnicos da IA são "
                "simulações da carreira. Valores de mercado são estimativas em "
                "R$ milhões; indicadores financeiros de fase não são balanços "
                "reais nem orçamento disponível. Trocas e valores de equilíbrio "
                "também são simulados e não alteram o caixa."
            ),
        }

    def get_market_squad_profile(
        self,
        user_id: str,
        slot: int,
        player_ids: list[str],
        as_of_date: str,
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if (
            not isinstance(player_ids, list)
            or len(player_ids) > 500
            or any(not isinstance(player_id, str) or not player_id for player_id in player_ids)
            or len(player_ids) != len(set(player_ids))
        ):
            raise StoreError(400, "Elenco inválido para avaliação de mercado.")
        try:
            date.fromisoformat(as_of_date)
        except (TypeError, ValueError) as error:
            raise StoreError(400, "Data da avaliação de mercado inválida.") from error
        if date.fromisoformat(as_of_date).isoformat() != as_of_date:
            raise StoreError(400, "Data da avaliação de mercado inválida.")
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT simulation_seed FROM saves
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            if not player_ids:
                return {
                    "technical_profile_mean": None,
                    "rating_basis": "UNAVAILABLE",
                    "player_count": 0,
                }
            player_scores: list[float] = []
            origins: set[str] = set()
            for player_id in player_ids:
                ratings, player_origins = self._technical_ratings(
                    connection, player_id, save["simulation_seed"], as_of_date
                )
                player_scores.append(
                    sum(
                        ratings[skill]
                        for skill in MatchEngine.TECHNICAL_SKILLS
                    ) / len(MatchEngine.TECHNICAL_SKILLS)
                )
                origins.update(player_origins.values())
        rating_basis = (
            "VERIFIED"
            if origins == {"REAL"}
            else "SIMULATED"
            if origins == {"SIMULATED"}
            else "MIXED"
        )
        return {
            "technical_profile_mean": round(
                sum(player_scores) / len(player_scores), 2
            ),
            "rating_basis": rating_basis,
            "player_count": len(player_scores),
        }

    def set_tactics(
        self, user_id: str, slot: int, formation: Any, style: Any
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(formation, str) or formation not in MatchEngine.FORMATION_EFFECTS:
            raise StoreError(400, "Formação tática inválida.")
        if not isinstance(style, str) or style not in MatchEngine.STYLE_EFFECTS:
            raise StoreError(400, "Estilo tático inválido.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            connection.execute(
                """
                INSERT INTO career_tactics (user_id, slot, formation, style)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (user_id, slot) DO UPDATE SET
                    formation = excluded.formation,
                    style = excluded.style,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (user_id, slot, formation, style),
            )
            updated_at = connection.execute(
                """
                SELECT updated_at FROM career_tactics
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()["updated_at"]
        return {
            "formation": formation,
            "style": style,
            "updated_at": updated_at,
        }

    @staticmethod
    def _market_shortlist_rows(
        connection: sqlite3.Connection, user_id: str, slot: int
    ) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in connection.execute(
                """
                SELECT player_id, player_name, club_id, club_name, position,
                    contract_start_date, contract_end_date,
                    source, license, source_date, added_at
                FROM career_market_shortlists
                WHERE user_id = ? AND slot = ?
                ORDER BY added_at, player_name
                """,
                (user_id, slot),
            ).fetchall()
        ]

    def get_market_shortlist_targets(
        self, user_id: str, slot: int
    ) -> list[dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            return self._market_shortlist_rows(connection, user_id, slot)

    def get_market_shortlist(self, user_id: str, slot: int) -> list[str]:
        return [
            target["player_id"]
            for target in self.get_market_shortlist_targets(user_id, slot)
        ]

    def get_youth_academy(self, user_id: str, slot: int) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT club_id, season_start, current_day, simulation_seed
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            )
            intake_year = current_date.year
            records = connection.execute(
                """
                SELECT intake_year, prospect_id, requested_at, due_date, report_json
                FROM career_youth_scouting
                WHERE user_id = ? AND slot = ?
                ORDER BY intake_year DESC, requested_at DESC
                """,
                (user_id, slot),
            ).fetchall()
            records_by_id = {
                (row["intake_year"], row["prospect_id"]): row for row in records
            }
            updated_records: dict[tuple[int, str], dict[str, Any]] = {}
            for row in records:
                record = dict(row)
                key = (record["intake_year"], record["prospect_id"])
                if record["report_json"] is None and date.fromisoformat(
                    record["due_date"]
                ) <= current_date:
                    intake = generate_youth_intake(
                        save["simulation_seed"],
                        save["club_id"],
                        record["intake_year"],
                    )
                    prospect = next(
                        (
                            item
                            for item in intake
                            if item["prospect_id"] == record["prospect_id"]
                        ),
                        None,
                    )
                    if prospect is None:
                        raise StoreError(500, "Prospecto observado não encontrado.")
                    report = scout_youth_prospect(
                        save["simulation_seed"], prospect
                    )
                    record["report_json"] = json.dumps(
                        report, ensure_ascii=False, sort_keys=True
                    )
                    connection.execute(
                        """
                        UPDATE career_youth_scouting SET report_json = ?
                        WHERE user_id = ? AND slot = ? AND intake_year = ?
                            AND prospect_id = ?
                        """,
                        (
                            record["report_json"],
                            user_id,
                            slot,
                            record["intake_year"],
                            record["prospect_id"],
                        ),
                    )
                updated_records[key] = record

            current_intake = generate_youth_intake(
                save["simulation_seed"], save["club_id"], intake_year
            )
            prospects = []
            for prospect in current_intake:
                record = records_by_id.get((intake_year, prospect["prospect_id"]))
                if record is None:
                    status = "AVAILABLE"
                    due_date = None
                    report = None
                else:
                    current_record = updated_records[
                        (intake_year, prospect["prospect_id"])
                    ]
                    status = (
                        "REPORTED"
                        if current_record["report_json"] is not None
                        else "SCOUTING"
                    )
                    due_date = current_record["due_date"]
                    report = (
                        json.loads(current_record["report_json"])
                        if current_record["report_json"] is not None
                        else None
                    )
                prospects.append(
                    {
                        key: value
                        for key, value in prospect.items()
                        if key != "potential"
                    }
                    | {
                        "status": status,
                        "report_due_date": due_date,
                        "scouting_report": report,
                    }
                )

            history = []
            for row in records:
                record = updated_records[(row["intake_year"], row["prospect_id"])]
                intake = generate_youth_intake(
                    save["simulation_seed"], save["club_id"], row["intake_year"]
                )
                prospect = next(
                    item
                    for item in intake
                    if item["prospect_id"] == row["prospect_id"]
                )
                history.append(
                    {
                        "prospect_id": prospect["prospect_id"],
                        "name": prospect["name"],
                        "intake_year": row["intake_year"],
                        "origin": prospect["origin"],
                        "status": (
                            "REPORTED"
                            if record["report_json"] is not None
                            else "SCOUTING"
                        ),
                        "report_due_date": record["due_date"],
                        "scouting_report": (
                            json.loads(record["report_json"])
                            if record["report_json"] is not None
                            else None
                        ),
                    }
                )
            used = sum(
                1 for row in records if row["intake_year"] == intake_year
            )
            return {
                "intake_year": intake_year,
                "prospects": prospects,
                "scouting_history": history,
                "scouting_slots_used": used,
                "scouting_slots_total": SCOUTING_LIMIT_PER_INTAKE,
                "scouting_days": SCOUTING_DAYS,
                "origin": "SIMULATED",
                "disclaimer": (
                    "Prospectos e avaliações são simulados; não são registros "
                    "biográficos de atletas reais. Potencial não é garantia."
                ),
            }

    def scout_youth_prospect(
        self, user_id: str, slot: int, prospect_id: str
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(prospect_id, str) or not prospect_id:
            raise StoreError(400, "Prospecto inválido.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                """
                SELECT club_id, season_start, current_day, simulation_seed
                FROM saves WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            )
            intake_year = current_date.year
            prospects = generate_youth_intake(
                save["simulation_seed"], save["club_id"], intake_year
            )
            if prospect_id not in {item["prospect_id"] for item in prospects}:
                raise StoreError(400, "Prospecto não pertence à base deste save.")
            existing = connection.execute(
                """
                SELECT 1 FROM career_youth_scouting
                WHERE user_id = ? AND slot = ? AND intake_year = ?
                    AND prospect_id = ?
                """,
                (user_id, slot, intake_year, prospect_id),
            ).fetchone()
            if existing is None:
                used = connection.execute(
                    """
                    SELECT COUNT(*) AS count FROM career_youth_scouting
                    WHERE user_id = ? AND slot = ? AND intake_year = ?
                    """,
                    (user_id, slot, intake_year),
                ).fetchone()["count"]
                if used >= SCOUTING_LIMIT_PER_INTAKE:
                    raise StoreError(
                        409,
                        "Limite de observações desta temporada da base atingido.",
                    )
                due_date = current_date + timedelta(days=SCOUTING_DAYS)
                connection.execute(
                    """
                    INSERT INTO career_youth_scouting (
                        user_id, slot, intake_year, prospect_id,
                        requested_at, due_date
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        slot,
                        intake_year,
                        prospect_id,
                        current_date.isoformat(),
                        due_date.isoformat(),
                    ),
                )
        return self.get_youth_academy(user_id, slot)

    def add_market_target(
        self, user_id: str, slot: int, candidate: dict[str, Any]
    ) -> list[dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(candidate, dict):
            raise StoreError(400, "Dados do atleta inválidos.")
        required_fields = (
            "player_id",
            "player_name",
            "club_id",
            "club_name",
            "source",
            "license",
            "source_date",
        )
        if any(
            not isinstance(candidate.get(field), str)
            or not candidate[field].strip()
            for field in required_fields
        ) or len(candidate["player_id"]) > 160:
            raise StoreError(400, "ID de atleta inválido.")
        if candidate.get("position") is not None and not isinstance(
            candidate["position"], str
        ):
            raise StoreError(400, "Posição do atleta inválida.")
        for field in ("contract_start_date", "contract_end_date"):
            value = candidate.get(field)
            if value is not None:
                try:
                    is_valid_date = date.fromisoformat(value).isoformat() == value
                except (TypeError, ValueError):
                    is_valid_date = False
                if not is_valid_date:
                    raise StoreError(400, "Data contratual do atleta inválida.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            connection.execute(
                """
                INSERT INTO career_market_shortlists (
                    user_id, slot, player_id, player_name, club_id, club_name,
                    position, contract_start_date, contract_end_date,
                    source, license, source_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (user_id, slot, player_id) DO UPDATE SET
                    player_name = excluded.player_name,
                    club_id = excluded.club_id,
                    club_name = excluded.club_name,
                    position = excluded.position,
                    contract_start_date = excluded.contract_start_date,
                    contract_end_date = excluded.contract_end_date,
                    source = excluded.source,
                    license = excluded.license,
                    source_date = excluded.source_date,
                    added_at = CURRENT_TIMESTAMP
                """,
                (
                    user_id,
                    slot,
                    candidate["player_id"],
                    candidate["player_name"],
                    candidate["club_id"],
                    candidate["club_name"],
                    candidate.get("position"),
                    candidate.get("contract_start_date"),
                    candidate.get("contract_end_date"),
                    candidate["source"],
                    candidate["license"],
                    candidate["source_date"],
                ),
            )
            return self._market_shortlist_rows(connection, user_id, slot)

    def remove_market_target(
        self, user_id: str, slot: int, player_id: str
    ) -> list[dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(player_id, str) or not player_id.strip() or len(player_id) > 160:
            raise StoreError(400, "ID de atleta inválido.")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            connection.execute(
                """
                DELETE FROM career_market_shortlists
                WHERE user_id = ? AND slot = ? AND player_id = ?
                """,
                (user_id, slot, player_id),
            )
            return self._market_shortlist_rows(connection, user_id, slot)

    @staticmethod
    def _date_for_day(season_start: int, current_day: int) -> date:
        if current_day < 1:
            raise StoreError(500, "O dia atual do save está inválido.")
        try:
            return date(season_start, 1, 1) + timedelta(days=current_day - 1)
        except (OverflowError, ValueError) as error:
            raise StoreError(400, "A data da carreira excede o calendário suportado.") from error

    @staticmethod
    def _encode_scheduled_event(
        event_key: Any,
        event_type: Any,
        due_date: Any,
        payload: Any,
        reason_codes: Any,
    ) -> tuple[str, str, str, str, str]:
        if not isinstance(event_key, str) or not event_key.strip() or len(event_key) > 160:
            raise StoreError(400, "A chave do evento é obrigatória.")
        if not isinstance(event_type, str) or not re.fullmatch(
            r"[A-Z][A-Z0-9_]{0,59}", event_type
        ):
            raise StoreError(400, "Tipo de evento inválido.")
        if not isinstance(payload, dict) or (
            reason_codes is not None
            and (
                not isinstance(reason_codes, list)
                or any(
                    not isinstance(code, str) or not code.strip()
                    for code in reason_codes
                )
            )
        ):
            raise StoreError(400, "Payload e códigos de motivo possuem formato inválido.")
        if event_type in {"FIXTURE", "FRIENDLY"} and (
            not isinstance(payload.get("fixture_id"), str)
            or not payload["fixture_id"]
            or not isinstance(payload.get("home_club_id"), str)
            or not isinstance(payload.get("away_club_id"), str)
            or payload["home_club_id"] == payload["away_club_id"]
        ):
            raise StoreError(400, "Partida agendada precisa identificar seus dois clubes.")
        if event_type in {"FIXTURE", "FRIENDLY"}:
            for key in ("home_player_ids", "away_player_ids"):
                player_ids = payload.get(key, [])
                if (
                    not isinstance(player_ids, list)
                    or any(not isinstance(player_id, str) or not player_id for player_id in player_ids)
                    or len(player_ids) != len(set(player_ids))
                ):
                    raise StoreError(400, "IDs de jogadores da partida inválidos.")
        try:
            parsed_date = date.fromisoformat(due_date)
            if parsed_date.isoformat() != due_date:
                raise ValueError
            payload_json = json.dumps(
                payload, ensure_ascii=False, allow_nan=False, sort_keys=True
            )
            reason_codes_json = json.dumps(
                reason_codes or [], ensure_ascii=False, allow_nan=False
            )
        except (TypeError, ValueError) as error:
            raise StoreError(400, "Data ou conteúdo do evento inválido.") from error
        return (
            event_key,
            event_type,
            parsed_date.isoformat(),
            payload_json,
            reason_codes_json,
        )

    def schedule_event(
        self,
        user_id: str,
        slot: int,
        event_key: str,
        event_type: str,
        due_date: str,
        payload: dict[str, Any],
        reason_codes: list[str] | None = None,
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        encoded = self._encode_scheduled_event(
            event_key, event_type, due_date, payload, reason_codes
        )
        event_key, event_type, due_date, payload_json, reason_codes_json = encoded
        due = date.fromisoformat(due_date)

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                """
                SELECT season_start, current_day, club_id FROM saves
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            existing = connection.execute(
                """
                SELECT id, event_type, due_date, payload_json, reason_codes_json
                FROM scheduled_events
                WHERE user_id = ? AND slot = ? AND event_key = ?
                """,
                (user_id, slot, event_key),
            ).fetchone()
            if existing:
                if (
                    existing["event_type"] != event_type
                    or existing["due_date"] != due_date
                    or existing["payload_json"] != payload_json
                    or existing["reason_codes_json"] != reason_codes_json
                ):
                    raise StoreError(409, "A chave já foi usada por outro evento.")
                return {
                    "id": existing["id"],
                    "event_key": event_key,
                    "event_type": existing["event_type"],
                    "due_date": existing["due_date"],
                    "payload": json.loads(existing["payload_json"]),
                    "reason_codes": json.loads(existing["reason_codes_json"]),
                    "duplicate": True,
                }
            if event_type in {"FIXTURE", "FRIENDLY"} and save["club_id"] in {
                payload.get("home_club_id"),
                payload.get("away_club_id"),
            }:
                same_day_events = connection.execute(
                    """
                    SELECT event_type, payload_json FROM scheduled_events
                    WHERE user_id = ? AND slot = ? AND due_date = ?
                        AND status = 'scheduled'
                        AND event_type IN ('FIXTURE', 'FRIENDLY')
                    """,
                    (user_id, slot, due_date),
                ).fetchall()
                has_club_match = any(
                    save["club_id"]
                    in {
                        json.loads(event["payload_json"]).get("home_club_id"),
                        json.loads(event["payload_json"]).get("away_club_id"),
                    }
                    for event in same_day_events
                )
                if has_club_match:
                    raise StoreError(
                        409,
                        "Já existe uma partida agendada para o clube nessa data.",
                    )
            current_date = self._date_for_day(save["season_start"], save["current_day"])
            if due < current_date:
                raise StoreError(400, "O evento não pode ser agendado no passado.")
            event_id = str(uuid.uuid4())
            connection.execute(
                """
                INSERT INTO scheduled_events (
                    id, user_id, slot, event_key, event_type, due_date,
                    payload_json, reason_codes_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    user_id,
                    slot,
                    event_key,
                    event_type,
                    due_date,
                    payload_json,
                    reason_codes_json,
                ),
            )
        return {
            "id": event_id,
            "event_key": event_key,
            "event_type": event_type,
            "due_date":             due_date,
            "payload": json.loads(payload_json),
            "reason_codes": json.loads(reason_codes_json),
            "duplicate": False,
        }

    def advance_days(
        self, user_id: str, slot: int, days: int, idempotency_key: str
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 31:
            raise StoreError(400, "Avance entre 1 e 31 dias por vez.")
        if not idempotency_key.strip() or len(idempotency_key) > 160:
            raise StoreError(400, "A chave de avanço é obrigatória.")

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            save = connection.execute(
                """
                SELECT season_start, current_day, simulation_seed, club_id,
                    catalog_season_id
                FROM saves
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            saved_lineup = connection.execute(
                """
                SELECT player_ids_json FROM career_lineups
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            preferred_lineup_ids = (
                json.loads(saved_lineup["player_ids_json"]) if saved_lineup else []
            )
            saved_tactics = connection.execute(
                """
                SELECT formation, style FROM career_tactics
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            user_tactics = (
                dict(saved_tactics)
                if saved_tactics
                else {"formation": "4-4-2", "style": "balanced"}
            )
            previous = connection.execute(
                """
                SELECT days, result_json FROM clock_advances
                WHERE user_id = ? AND slot = ? AND idempotency_key = ?
                """,
                (user_id, slot, idempotency_key),
            ).fetchone()
            if previous:
                if previous["days"] != days:
                    raise StoreError(409, "A chave já foi usada para outro avanço.")
                return {**json.loads(previous["result_json"]), "duplicate": True}

            first_day = save["current_day"]
            processed_events = 0
            for day_number in range(first_day, first_day + days):
                event_date = self._date_for_day(save["season_start"], day_number)
                iso_date = event_date.isoformat()
                connection.execute(
                    """
                    UPDATE career_player_conditions
                    SET fitness = MIN(100.0, fitness + 5.0 + stamina_rating * 0.03),
                        competitive_rhythm = MAX(65.0, competitive_rhythm - 0.18)
                    WHERE user_id = ? AND slot = ?
                    """,
                    (user_id, slot),
                )
                connection.execute(
                    """
                    UPDATE career_player_conditions
                    SET injury_type = NULL, injury_return_date = NULL
                    WHERE user_id = ? AND slot = ?
                        AND injury_return_date IS NOT NULL
                        AND injury_return_date <= ?
                    """,
                    (user_id, slot, iso_date),
                )
                connection.execute(
                    """
                    UPDATE career_player_conditions
                    SET rehab_until_date = NULL, rehab_started_date = NULL
                    WHERE user_id = ? AND slot = ?
                        AND rehab_until_date IS NOT NULL
                        AND rehab_until_date <= ?
                    """,
                    (user_id, slot, iso_date),
                )
                self._process_living_world_day(
                    connection,
                    user_id,
                    slot,
                    save["catalog_season_id"],
                    save["club_id"],
                    save["simulation_seed"],
                    iso_date,
                )
                scheduled = connection.execute(
                    """
                    SELECT id, event_key, event_type, payload_json, reason_codes_json
                    FROM scheduled_events
                    WHERE user_id = ? AND slot = ? AND status = 'scheduled'
                        AND due_date = ?
                    ORDER BY event_key
                    """,
                    (user_id, slot, iso_date),
                ).fetchall()
                for event in scheduled:
                    connection.execute(
                        """
                        INSERT INTO career_events (
                            id, user_id, slot, idempotency_key, event_type,
                            occurred_at, payload_json, reason_codes_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
                        """,
                        (
                            str(uuid.uuid4()),
                            user_id,
                            slot,
                            f"schedule:{event['event_key']}",
                            event["event_type"],
                            f"{iso_date}T00:00:00Z",
                            event["payload_json"],
                            event["reason_codes_json"],
                        ),
                    )
                    if event["event_type"] in {"FIXTURE", "FRIENDLY"}:
                        fixture_payload = json.loads(event["payload_json"])
                        home_player_ids = fixture_payload.get("home_player_ids", [])
                        away_player_ids = fixture_payload.get("away_player_ids", [])
                        home_players: list[dict[str, Any]] = []
                        away_players: list[dict[str, Any]] = []
                        if len(home_player_ids) >= MatchEngine.STARTING_PLAYERS and len(
                            away_player_ids
                        ) >= MatchEngine.STARTING_PLAYERS:
                            home_players = self._load_match_roster(
                                connection,
                                user_id,
                                slot,
                                home_player_ids,
                                save["simulation_seed"],
                                iso_date,
                            )
                            away_players = self._load_match_roster(
                                connection,
                                user_id,
                                slot,
                                away_player_ids,
                                save["simulation_seed"],
                                iso_date,
                            )
                        preferred_home_lineup_ids = (
                            preferred_lineup_ids
                            if save["club_id"] == fixture_payload["home_club_id"]
                            else []
                        )
                        preferred_away_lineup_ids = (
                            preferred_lineup_ids
                            if save["club_id"] == fixture_payload["away_club_id"]
                            else []
                        )
                        home_is_user = (
                            save["club_id"] == fixture_payload["home_club_id"]
                        )
                        away_is_user = (
                            save["club_id"] == fixture_payload["away_club_id"]
                        )
                        home_coach = (
                            neutral_coach_profile()
                            if home_is_user
                            else self._ensure_club_coach(
                                connection,
                                user_id,
                                slot,
                                fixture_payload["home_club_id"],
                                save["simulation_seed"],
                            )
                        )
                        away_coach = (
                            neutral_coach_profile()
                            if away_is_user
                            else self._ensure_club_coach(
                                connection,
                                user_id,
                                slot,
                                fixture_payload["away_club_id"],
                                save["simulation_seed"],
                            )
                        )
                        match_conditions = MatchEngine.simulated_conditions(
                            save["simulation_seed"],
                            fixture_payload["fixture_id"],
                        )

                        def tactics_for(
                            is_user: bool,
                            coach: dict[str, Any],
                            roster: list[dict[str, Any]],
                        ) -> dict[str, str]:
                            if is_user:
                                return user_tactics
                            average_fitness = (
                                sum(player["fitness"] for player in roster)
                                / len(roster)
                                if roster
                                else 100.0
                            )
                            return simulated_coach_tactics(
                                coach,
                                average_fitness,
                                conditions=match_conditions,
                            )

                        home_tactics = tactics_for(
                            home_is_user, home_coach, home_players
                        )
                        away_tactics = tactics_for(
                            away_is_user, away_coach, away_players
                        )
                        match_result = MatchEngine.simulate(
                            fixture_payload["home_club_id"],
                            fixture_payload["away_club_id"],
                            save["simulation_seed"],
                            fixture_payload["fixture_id"],
                            home_players,
                            away_players,
                            preferred_home_lineup_ids,
                            preferred_away_lineup_ids,
                            home_tactics,
                            away_tactics,
                            home_coach,
                            away_coach,
                            conditions=match_conditions,
                        )
                        match_result["post_match_report"] = (
                            self._build_post_match_report(connection, match_result)
                        )
                        coach_records: dict[str, dict[str, Any]] = {}
                        for side, club_id, goals_for, goals_against in (
                            (
                                "home",
                                fixture_payload["home_club_id"],
                                match_result["home_goals"],
                                match_result["away_goals"],
                            ),
                            (
                                "away",
                                fixture_payload["away_club_id"],
                                match_result["away_goals"],
                                match_result["home_goals"],
                            ),
                        ):
                            if club_id == save["club_id"]:
                                coach_records[side] = {
                                    "coach_id": None,
                                    "origin": "USER_CONTROLLED",
                                }
                                continue
                            if event["event_type"] == "FRIENDLY":
                                coach_records[side] = {
                                    "coach_id": None,
                                    "origin": "SIMULATED_NOT_COUNTED",
                                }
                                continue
                            self._ensure_club_coach(
                                connection,
                                user_id,
                                slot,
                                club_id,
                                save["simulation_seed"],
                            )
                            coach_records[side] = self._record_coach_match(
                                connection,
                                user_id,
                                slot,
                                club_id,
                                save["simulation_seed"],
                                goals_for,
                                goals_against,
                            )
                        match_result["coach_records"] = coach_records
                        if event["event_type"] == "FIXTURE":
                            match_result["world_club_phases"] = {
                                side: self._record_world_club_result(
                                    connection,
                                    user_id,
                                    slot,
                                    club_id,
                                    save["simulation_seed"],
                                    iso_date,
                                    goals_for,
                                    goals_against,
                                )
                                for side, club_id, goals_for, goals_against in (
                                    (
                                        "home",
                                        fixture_payload["home_club_id"],
                                        match_result["home_goals"],
                                        match_result["away_goals"],
                                    ),
                                    (
                                        "away",
                                        fixture_payload["away_club_id"],
                                        match_result["away_goals"],
                                        match_result["home_goals"],
                                    ),
                                )
                            }
                        for player_update in match_result["player_updates"]:
                            connection.execute(
                                """
                                UPDATE career_player_conditions
                                SET fitness = ?, competitive_rhythm = ?,
                                    development_rating = ?,
                                    last_played_date = ?,
                                    matches_played = matches_played + 1,
                                    total_minutes = total_minutes + ?
                                WHERE user_id = ? AND slot = ? AND player_id = ?
                                """,
                                (
                                    player_update["fitness_after"],
                                    player_update["competitive_rhythm_after"],
                                    player_update["development_rating_after"],
                                    iso_date,
                                    player_update["minutes_played"],
                                    user_id,
                                    slot,
                                    player_update["player_id"],
                                ),
                            )
                        home_player_set = set(home_player_ids)
                        away_player_set = set(away_player_ids)
                        competition = fixture_payload.get("competition")
                        for player_update in match_result["player_updates"]:
                            player_id = player_update["player_id"]
                            if player_id in home_player_set:
                                player_club_id = fixture_payload["home_club_id"]
                                team_goals = match_result["home_goals"]
                                opponent_goals = match_result["away_goals"]
                            elif player_id in away_player_set:
                                player_club_id = fixture_payload["away_club_id"]
                                team_goals = match_result["away_goals"]
                                opponent_goals = match_result["home_goals"]
                            else:
                                continue
                            if (
                                event["event_type"] == "FRIENDLY"
                                and player_club_id != save["club_id"]
                            ):
                                continue
                            previous_career = connection.execute(
                                """
                                SELECT appearances, goals, assists, wins, draws,
                                    losses, recent_form, competitions_json
                                FROM career_player_careers
                                WHERE user_id = ? AND slot = ? AND player_id = ?
                                """,
                                (user_id, slot, player_id),
                            ).fetchone()
                            career_stats = (
                                dict(previous_career)
                                if previous_career
                                else {
                                    "appearances": 0,
                                    "goals": 0,
                                    "assists": 0,
                                    "wins": 0,
                                    "draws": 0,
                                    "losses": 0,
                                    "recent_form": 50.0,
                                    "competitions_json": "[]",
                                }
                            )
                            competitions = json.loads(
                                career_stats["competitions_json"]
                            )
                            if isinstance(competition, str) and competition:
                                competitions = sorted(
                                    set(competitions) | {competition}
                                )
                            player_goals = player_update["goals"]
                            player_assists = player_update["assists"]
                            wins = int(team_goals > opponent_goals)
                            draws = int(team_goals == opponent_goals)
                            losses = int(team_goals < opponent_goals)
                            result_form = (
                                66.0
                                if wins
                                else 52.0
                                if draws
                                else 36.0
                            ) + min(12.0, player_goals * 4.0)
                            recent_form = round(
                                career_stats["recent_form"] * 0.75
                                + result_form * 0.25,
                                2,
                            )
                            connection.execute(
                                """
                                INSERT INTO career_player_careers (
                                    user_id, slot, player_id, appearances, goals,
                                    assists, wins, draws, losses, recent_form,
                                    competitions_json
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                                ON CONFLICT (user_id, slot, player_id) DO UPDATE SET
                                    appearances = excluded.appearances,
                                    goals = excluded.goals,
                                    assists = excluded.assists,
                                    wins = excluded.wins,
                                    draws = excluded.draws,
                                    losses = excluded.losses,
                                    recent_form = excluded.recent_form,
                                    competitions_json = excluded.competitions_json
                                """,
                                (
                                    user_id,
                                    slot,
                                    player_id,
                                    career_stats["appearances"] + 1,
                                    career_stats["goals"] + player_goals,
                                    career_stats["assists"] + player_assists,
                                    career_stats["wins"] + wins,
                                    career_stats["draws"] + draws,
                                    career_stats["losses"] + losses,
                                    recent_form,
                                    json.dumps(competitions, ensure_ascii=False),
                                ),
                            )
                            if (
                                event["event_type"] == "FIXTURE"
                                and isinstance(competition, str)
                                and competition
                                and fixture_payload.get("catalog_season_id")
                            ):
                                player_name = self._world_player_name(
                                    connection, player_id
                                ) or player_id
                                connection.execute(
                                    """
                                    INSERT INTO career_season_player_stats (
                                        user_id, slot, season_id, competition,
                                        player_id, player_name, club_id, position,
                                        age, appearances, minutes, goals, assists,
                                        saves, rating_total
                                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                                    ON CONFLICT (
                                        user_id, slot, season_id, competition,
                                        player_id
                                    ) DO UPDATE SET
                                        appearances = appearances + 1,
                                        minutes = minutes + excluded.minutes,
                                        goals = goals + excluded.goals,
                                        assists = assists + excluded.assists,
                                        saves = saves + excluded.saves,
                                        rating_total = rating_total
                                            + excluded.rating_total
                                    """,
                                    (
                                        user_id,
                                        slot,
                                        fixture_payload["catalog_season_id"],
                                        competition,
                                        player_id,
                                        player_name,
                                        player_club_id,
                                        player_update.get("position"),
                                        player_update.get("age"),
                                        player_update["minutes_played"],
                                        player_goals,
                                        player_assists,
                                        player_update["saves"],
                                        player_update["player_rating"],
                                    ),
                                )
                        for injury in match_result["injury_events"]:
                            recovery_date = (
                                event_date
                                + timedelta(days=injury["recovery_days"])
                            ).isoformat()
                            rehab_days = 45 if injury["injury_type"] == "LCA" else 21
                            rehab_until = (
                                date.fromisoformat(recovery_date)
                                + timedelta(days=rehab_days)
                            ).isoformat()
                            connection.execute(
                                """
                                UPDATE career_player_conditions
                                SET injury_type = ?, injury_return_date = ?,
                                    rehab_until_date = ?, rehab_started_date = ?,
                                    long_term_rating_penalty = MIN(
                                        0.30,
                                        long_term_rating_penalty + ?
                                    )
                                WHERE user_id = ? AND slot = ? AND player_id = ?
                                """,
                                (
                                    injury["injury_type"],
                                    recovery_date,
                                    rehab_until,
                                    recovery_date,
                                    injury["long_term_rating_penalty"],
                                    user_id,
                                    slot,
                                    injury["player_id"],
                                ),
                            )
                        match_payload = {
                            **match_result,
                            "title": fixture_payload.get("title"),
                            "scheduled_at": fixture_payload.get("scheduled_at"),
                            "fixture_id": fixture_payload["fixture_id"],
                            "catalog_season_id": fixture_payload.get(
                                "catalog_season_id"
                            ),
                            "competition": fixture_payload.get("competition"),
                            "base_competition": fixture_payload.get(
                                "base_competition"
                            ),
                            "division": fixture_payload.get("division"),
                            "phase": fixture_payload.get("phase"),
                            "group": fixture_payload.get("group"),
                            "source_event_type": event["event_type"],
                            "revenue_estimate": fixture_payload.get(
                                "revenue_estimate"
                            ),
                        }
                        connection.execute(
                            """
                            INSERT INTO career_events (
                                id, user_id, slot, idempotency_key, event_type,
                                occurred_at, payload_json, reason_codes_json
                            ) VALUES (?, ?, ?, ?, 'MATCH_RESULT', ?, ?, ?)
                            ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
                            """,
                            (
                                str(uuid.uuid4()),
                                user_id,
                                slot,
                                f"match-result:{fixture_payload['fixture_id']}",
                                f"{iso_date}T23:59:58Z",
                                json.dumps(match_payload, ensure_ascii=False),
                                json.dumps(
                                    [
                                        "SIMULATED_MATCH",
                                        f"{match_result['rating_basis']}_RATING_BASIS",
                                        f"FITNESS_{match_result['fitness_coverage']}",
                                        "COACH_QUALITY_SIMULATED",
                                    ]
                                ),
                            ),
                        )
                        for side, club_id in (
                            ("home", fixture_payload["home_club_id"]),
                            ("away", fixture_payload["away_club_id"]),
                        ):
                            match_record = coach_records[side]
                            if (
                                event["event_type"] == "FRIENDLY"
                                or match_record["origin"] != "SIMULATED"
                            ):
                                continue
                            self._review_ai_coach(
                                connection,
                                user_id,
                                slot,
                                club_id,
                                save["club_id"],
                                save["simulation_seed"],
                                iso_date,
                                match_record,
                            )
                    connection.execute(
                        "UPDATE scheduled_events SET status = 'processed' WHERE id = ?",
                        (event["id"],),
                    )
                    if event["event_type"] == "FIXTURE":
                        self._record_competition_prize_estimate(
                            connection,
                            user_id,
                            slot,
                            save["club_id"],
                            fixture_payload,
                            iso_date,
                        )
                    processed_events += 1

                connection.execute(
                    """
                    INSERT INTO career_events (
                        id, user_id, slot, idempotency_key, event_type,
                        occurred_at, payload_json, reason_codes_json
                    ) VALUES (?, ?, ?, ?, 'DAY_PROCESSED', ?, ?, ?)
                    ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
                    """,
                    (
                        str(uuid.uuid4()),
                        user_id,
                        slot,
                        f"clock:{iso_date}",
                        f"{iso_date}T23:59:59Z",
                        json.dumps(
                            {"day": day_number, "date": iso_date},
                            ensure_ascii=False,
                        ),
                        json.dumps(["CLOCK_ADVANCE"]),
                    ),
                )

                self._schedule_completed_serie_c_quadrangular(
                    connection, user_id, slot, iso_date
                )

            new_day = first_day + days
            current_date = self._date_for_day(save["season_start"], new_day).isoformat()
            connection.execute(
                "UPDATE saves SET current_day = ? WHERE user_id = ? AND slot = ?",
                (new_day, user_id, slot),
            )
            result = {
                "current_day": new_day,
                "current_date": current_date,
                "advanced_days": days,
                "processed_events": processed_events,
            }
            connection.execute(
                """
                INSERT INTO clock_advances (
                    user_id, slot, idempotency_key, days, result_json
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    slot,
                    idempotency_key,
                    days,
                    json.dumps(result, ensure_ascii=False),
                ),
            )
        return {**result, "duplicate": False}

    @staticmethod
    def _build_post_match_report(
        connection: sqlite3.Connection,
        match_result: dict[str, Any],
    ) -> dict[str, Any]:
        club_ids = {
            match_result["home_club_id"],
            match_result["away_club_id"],
        }
        placeholders = ",".join("?" for _ in club_ids)
        entities_exist = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'world_entities'"
        ).fetchone()
        club_names = (
            {
                row["id"]: row["name"]
                for row in connection.execute(
                    f"SELECT id, name FROM world_entities WHERE id IN ({placeholders})",
                    sorted(club_ids),
                ).fetchall()
            }
            if entities_exist
            else {}
        )
        shots = match_result.get("shot_events", [])
        team_reports: dict[str, dict[str, Any]] = {}
        for side in ("home", "away"):
            club_id = match_result[f"{side}_club_id"]
            opponent_side = "away" if side == "home" else "home"
            team_shots = [shot for shot in shots if shot["club_id"] == club_id]
            conceded_shots = [
                shot for shot in shots
                if shot["club_id"] == match_result[f"{opponent_side}_club_id"]
            ]
            possessions = match_result[f"{side}_possessions"]
            total_possessions = (
                match_result["home_possessions"] + match_result["away_possessions"]
            )
            goals_for = match_result[f"{side}_goals"]
            goals_against = match_result[f"{opponent_side}_goals"]
            player_rows = [
                update
                for update in match_result["player_updates"]
                if update.get("club_id") == club_id
            ]

            def describe_players(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
                return [
                    {
                        "player_id": row["player_id"],
                        "name": CareerStore._world_player_name(
                            connection, row["player_id"]
                        ) or row["player_id"],
                        "rating": row["player_rating"],
                        "minutes": row["minutes_played"],
                        "goals": row["goals"],
                        "assists": row["assists"],
                    }
                    for row in rows
                ]

            top_players = sorted(
                player_rows,
                key=lambda row: (
                    row["player_rating"],
                    row["minutes_played"],
                    row["player_id"],
                ),
                reverse=True,
            )[:3]
            difficult_players = sorted(
                player_rows,
                key=lambda row: (
                    row["player_rating"],
                    -row["minutes_played"],
                    row["player_id"],
                ),
            )[:3]
            sector_counts = {
                sector: sum(shot["sector"] == sector for shot in conceded_shots)
                for sector in ("left", "center", "right")
            }
            vulnerable_sector = max(
                sector_counts, key=sector_counts.get
            ) if any(sector_counts.values()) else None
            shots_count = len(team_shots)
            xg = round(sum(shot["xg"] for shot in team_shots), 3)
            clear_chances = sum(shot["clear_chance"] for shot in team_shots)
            missed_clear = sum(
                shot["clear_chance"] and not shot["goal"] for shot in team_shots
            )
            team_reports[side] = {
                "club_id": club_id,
                "club_name": club_names.get(club_id, club_id),
                "possession_pct": round(
                    possessions / total_possessions * 100, 1
                ) if total_possessions else 0,
                "shots": shots_count,
                "shots_on_target": sum(shot["on_target"] for shot in team_shots),
                "clear_chances_created": clear_chances,
                "clear_chances_missed": missed_clear,
                "xg": xg,
                "goals_for": goals_for,
                "goals_against": goals_against,
                "shots_allowed": len(conceded_shots),
                "xg_allowed": round(
                    sum(shot["xg"] for shot in conceded_shots), 3
                ),
                "defensive_sector_shots_allowed": sector_counts,
                "vulnerable_sector": vulnerable_sector,
                "best_sector": (
                    max(
                        ("left", "center", "right"),
                        key=lambda sector: sum(
                            shot["sector"] == sector for shot in team_shots
                        ),
                    )
                    if team_shots
                    else None
                ),
                "standouts": describe_players(top_players),
                "difficulties": describe_players(difficult_players),
                "strategy": {
                    "formation": match_result["tactics_used"][side]["formation"],
                    "style": match_result["tactics_used"][side]["style"],
                    "shots_per_possession": round(
                        shots_count / possessions, 3
                    ) if possessions else 0,
                    "xg_per_shot": round(xg / shots_count, 3)
                    if shots_count else 0,
                },
                "origin": "SIMULATED",
            }
        home, away = team_reports["home"], team_reports["away"]
        if home["goals_for"] > away["goals_for"]:
            outcome = f"{home['club_name']} venceu por {home['goals_for']} a {away['goals_for']}"
        elif away["goals_for"] > home["goals_for"]:
            outcome = f"{away['club_name']} venceu por {away['goals_for']} a {home['goals_for']}"
        else:
            outcome = f"{home['club_name']} e {away['club_name']} empataram em {home['goals_for']} a {away['goals_for']}"
        defensive_observation = ""
        if home["vulnerable_sector"]:
            defensive_observation = (
                f" O setor {home['vulnerable_sector']} do {home['club_name']} "
                f"sofreu {home['defensive_sector_shots_allowed'][home['vulnerable_sector']]} "
                "finalizações."
            )
        return {
            "summary": f"{outcome}.{defensive_observation}",
            "teams": team_reports,
            "clear_chance_definition": "Finalização com xG simulado igual ou superior a 0,20.",
            "origin": "SIMULATED",
            "calibrated": False,
        }

    @staticmethod
    def _schedule_completed_serie_c_quadrangular(
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        occurred_on: str,
    ) -> None:
        scheduled = connection.execute(
            """
            SELECT event_key, due_date, payload_json FROM scheduled_events
            WHERE user_id = ? AND slot = ? AND event_type = 'FIXTURE'
            """,
            (user_id, slot),
        ).fetchall()
        regular_by_season: dict[
            tuple[str, str], list[dict[str, Any]]
        ] = {}
        existing_phases: set[tuple[str, str]] = set()
        regular_fixture_today = False
        for event in scheduled:
            payload = json.loads(event["payload_json"])
            season_id = payload.get("catalog_season_id")
            competition = payload.get("competition")
            if not isinstance(season_id, str) or not isinstance(competition, str):
                continue
            key = (season_id, competition)
            if payload.get("phase") == "SERIE_C_QUADRANGULAR":
                existing_phases.add(key)
            elif payload.get("division") == "C":
                regular_by_season.setdefault(key, []).append(
                    {
                        "event_key": event["event_key"],
                        "due_date": event["due_date"],
                        "payload": payload,
                    }
                )
                if event["due_date"] == occurred_on:
                    regular_fixture_today = True
        if not regular_fixture_today:
            return

        attempted_phases = {
            row["idempotency_key"]
            for row in connection.execute(
                """
                SELECT idempotency_key FROM career_events
                WHERE user_id = ? AND slot = ?
                    AND event_type IN (
                        'TOURNAMENT_PHASE_SCHEDULED',
                        'TOURNAMENT_PHASE_UNAVAILABLE'
                    )
                """,
                (user_id, slot),
            ).fetchall()
        }
        match_rows = connection.execute(
            """
            SELECT payload_json FROM career_events
            WHERE user_id = ? AND slot = ? AND event_type = 'MATCH_RESULT'
            """,
            (user_id, slot),
        ).fetchall()
        results_by_season: dict[
            tuple[str, str], dict[str, dict[str, Any]]
        ] = {}
        for row in match_rows:
            result = json.loads(row["payload_json"])
            season_id = result.get("catalog_season_id")
            competition = result.get("competition")
            fixture_id = result.get("fixture_id")
            if (
                isinstance(season_id, str)
                and isinstance(competition, str)
                and isinstance(fixture_id, str)
                and result.get("source_event_type") == "FIXTURE"
            ):
                results_by_season.setdefault(
                    (season_id, competition), {}
                )[fixture_id] = result

        for key, regular_fixtures in regular_by_season.items():
            season_id, competition = key
            phase_key = f"serie-c-quadrangular:{season_id}"
            if key in existing_phases or phase_key in attempted_phases:
                continue
            fixture_ids = {
                fixture["payload"].get("fixture_id")
                for fixture in regular_fixtures
            }
            results = results_by_season.get(key, {})
            if (
                not fixture_ids
                or None in fixture_ids
                or fixture_ids != set(results)
            ):
                continue

            clubs_by_id: dict[str, dict[str, str]] = {}
            rosters_by_club: dict[str, list[str]] = {}
            for fixture in regular_fixtures:
                payload = fixture["payload"]
                for side in ("home", "away"):
                    club_id = payload.get(f"{side}_club_id")
                    if not isinstance(club_id, str) or not club_id:
                        continue
                    club_name = payload.get(f"{side}_club_name")
                    clubs_by_id[club_id] = {
                        "id": club_id,
                        "name": (
                            club_name
                            if isinstance(club_name, str) and club_name
                            else CareerStore._world_club_name(connection, club_id)
                        ),
                    }
                    player_ids = payload.get(f"{side}_player_ids", [])
                    if (
                        club_id not in rosters_by_club
                        and isinstance(player_ids, list)
                        and all(isinstance(player_id, str) for player_id in player_ids)
                    ):
                        rosters_by_club[club_id] = player_ids
            regular_results = [
                {
                    "home_club_id": result["home_club_id"],
                    "away_club_id": result["away_club_id"],
                    "home_goals": result["home_goals"],
                    "away_goals": result["away_goals"],
                }
                for result in results.values()
            ]
            table = build_standings(
                list(clubs_by_id.values()), regular_results
            )["table"]
            try:
                groups = build_serie_c_quadrangular_groups(table)
            except ValueError as error:
                unavailable_payload = {
                    "title": "Quadrangulares da Série C indisponíveis",
                    "season_id": season_id,
                    "competition": competition,
                    "reason": str(error),
                    "origin": "ESTIMATED",
                }
                connection.execute(
                    """
                    INSERT INTO career_events (
                        id, user_id, slot, idempotency_key, event_type,
                        occurred_at, payload_json, reason_codes_json
                    ) VALUES (?, ?, ?, ?, 'TOURNAMENT_PHASE_UNAVAILABLE',
                        ?, ?, ?)
                    ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
                    """,
                    (
                        str(uuid.uuid4()),
                        user_id,
                        slot,
                        phase_key,
                        f"{occurred_on}T23:59:59Z",
                        json.dumps(unavailable_payload, ensure_ascii=False),
                        json.dumps(["SERIE_C_PHASE_2_UNAVAILABLE"]),
                    ),
                )
                continue
            final_regular_date = max(
                date.fromisoformat(fixture["due_date"])
                for fixture in regular_fixtures
            )
            for group_name, group_clubs in groups.items():
                rounds = serie_c_quadrangular_rounds(group_clubs)
                for round_index, round_matches in enumerate(rounds, start=1):
                    due_date = (
                        final_regular_date + timedelta(days=round_index * 7)
                    ).isoformat()
                    for match_index, (home, away) in enumerate(
                        round_matches, start=1
                    ):
                        fixture_id = (
                            f"{season_id}:serie-c:{group_name}:"
                            f"round-{round_index}:match-{match_index}"
                        )
                        event_key = (
                            f"fixture:{season_id}:serie-c:{group_name}:"
                            f"round-{round_index}:match-{match_index}"
                        )
                        payload = {
                            "title": (
                                f"{home['club_name']} × {away['club_name']}"
                            ),
                            "description": (
                                f"{competition} · Quadrangular {group_name} · "
                                f"Rodada {round_index}"
                            ),
                            "fixture_id": fixture_id,
                            "catalog_season_id": season_id,
                            "competition": competition,
                            "base_competition": competition,
                            "division": "C",
                            "phase": "SERIE_C_QUADRANGULAR",
                            "group": group_name,
                            "round": round_index,
                            "home_club_id": home["club_id"],
                            "home_club_name": home["club_name"],
                            "away_club_id": away["club_id"],
                            "away_club_name": away["club_name"],
                            "home_player_ids": rosters_by_club.get(
                                home["club_id"], []
                            ),
                            "away_player_ids": rosters_by_club.get(
                                away["club_id"], []
                            ),
                            "scheduled_at": f"{due_date}T18:00:00Z",
                        }
                        connection.execute(
                            """
                            INSERT INTO scheduled_events (
                                id, user_id, slot, event_key, event_type,
                                due_date, payload_json, reason_codes_json
                            ) VALUES (?, ?, ?, ?, 'FIXTURE', ?, ?, ?)
                            """,
                            (
                                str(uuid.uuid4()),
                                user_id,
                                slot,
                                event_key,
                                due_date,
                                json.dumps(payload, ensure_ascii=False),
                                json.dumps(
                                    ["SERIE_C_QUADRANGULAR"],
                                    ensure_ascii=False,
                                ),
                            ),
                        )
            transition_payload = {
                "title": "Quadrangulares da Série C definidos",
                "season_id": season_id,
                "competition": competition,
                "groups": {
                    group: [
                        {
                            "club_id": club["club_id"],
                            "club_name": club["club_name"],
                        }
                        for club in group_clubs
                    ]
                    for group, group_clubs in groups.items()
                },
                "origin": "SIMULATED",
                "rules_confidence": "MEDIUM",
            }
            connection.execute(
                """
                INSERT INTO career_events (
                    id, user_id, slot, idempotency_key, event_type,
                    occurred_at, payload_json, reason_codes_json
                ) VALUES (?, ?, ?, ?, 'TOURNAMENT_PHASE_SCHEDULED', ?, ?, ?)
                ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
                """,
                (
                    str(uuid.uuid4()),
                    user_id,
                    slot,
                    phase_key,
                    f"{occurred_on}T23:59:59Z",
                    json.dumps(transition_payload, ensure_ascii=False),
                    json.dumps(["SERIE_C_PHASE_2"]),
                ),
            )

    @staticmethod
    def _record_competition_prize_estimate(
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        club_id: str,
        fixture_payload: dict[str, Any],
        occurred_date: str,
    ) -> None:
        if fixture_payload.get("phase") == "SERIE_C_QUADRANGULAR":
            return
        season_id = fixture_payload.get("catalog_season_id")
        competition = fixture_payload.get("competition")
        save = connection.execute(
            """
            SELECT catalog_season_id, season_start FROM saves
            WHERE user_id = ? AND slot = ?
            """,
            (user_id, slot),
        ).fetchone()
        if (
            not isinstance(season_id, str)
            or not season_id
            or not isinstance(competition, str)
            or save is None
            or save["catalog_season_id"] != season_id
        ):
            return
        CareerStore._record_competition_individual_awards(
            connection,
            user_id,
            slot,
            season_id,
            competition,
            occurred_date,
        )
        edition_year = save["season_start"]

        scheduled_rows = connection.execute(
            """
            SELECT payload_json FROM scheduled_events
            WHERE user_id = ? AND slot = ? AND event_type = 'FIXTURE'
            """,
            (user_id, slot),
        ).fetchall()
        season_fixtures = []
        for row in scheduled_rows:
            fixture = json.loads(row["payload_json"])
            if fixture.get("catalog_season_id") == season_id:
                season_fixtures.append(fixture)
        result_rows = connection.execute(
            """
            SELECT payload_json FROM career_events
            WHERE user_id = ? AND slot = ? AND event_type = 'MATCH_RESULT'
            """,
            (user_id, slot),
        ).fetchall()
        season_results = []
        for row in result_rows:
            result = json.loads(row["payload_json"])
            if (
                result.get("catalog_season_id") == season_id
                and result.get("source_event_type") == "FIXTURE"
            ):
                season_results.append(result)
        if not season_fixtures or len(season_fixtures) != len(season_results):
            return

        club_ids = sorted(
            {
                team_id
                for fixture in season_fixtures
                for team_id in (
                    fixture.get("home_club_id"),
                    fixture.get("away_club_id"),
                )
                if isinstance(team_id, str)
            }
        )
        if not club_ids:
            raise sqlite3.DatabaseError(
                "Competition fixtures have no club identifiers."
            )
        table_exists = connection.execute(
            """
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'world_entities'
            """
        ).fetchone()
        if table_exists is None:
            raise sqlite3.DatabaseError(
                "World catalog is required to record competition rewards."
            )
        placeholders = ",".join("?" for _ in club_ids)
        clubs = [
            dict(row)
            for row in connection.execute(
                f"""
                SELECT id, name FROM world_entities
                WHERE kind = 'club' AND id IN ({placeholders})
                """,
                club_ids,
            ).fetchall()
        ]
        results = [
            {
                "home_club_id": result.get("home_club_id"),
                "away_club_id": result.get("away_club_id"),
                "home_goals": result.get("home_goals"),
                "away_goals": result.get("away_goals"),
            }
            for result in season_results
        ]
        standings = build_standings(clubs, results)
        team = next(
            (
                row for row in standings["table"]
                if row["club_id"] == club_id
            ),
            None,
        )
        if team is None:
            raise sqlite3.DatabaseError(
                "The career club is missing from completed competition standings."
            )
        prize = estimate_prize_money(
            competition, team["position"], edition_year
        )
        if prize is None:
            return
        qualification_projection = qualification_paths_for_position(
            competition,
            team["position"],
            edition_year,
            len(clubs),
        )
        qualification_paths = (
            qualification_paths_for_champion(competition, edition_year)
            if team["position"] == 1
            else []
        )
        payload = {
            "title": f"Premiação estimada · {competition}",
            "competition": competition,
            "edition_year": edition_year,
            "club_id": club_id,
            "club_name": team["club_name"],
            "finish_position": team["position"],
            "prize": prize,
            "qualification_projection": qualification_projection,
            "qualification_paths": qualification_paths,
            "cash_credited": False,
            "origin": "SIMULATED",
        }
        connection.execute(
            """
            INSERT INTO career_events (
                id, user_id, slot, idempotency_key, event_type,
                occurred_at, payload_json, reason_codes_json
            ) VALUES (?, ?, ?, ?, 'COMPETITION_PRIZE_ESTIMATE', ?, ?, ?)
            ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
            """,
            (
                str(uuid.uuid4()),
                user_id,
                slot,
                f"competition-prize:{season_id}:{club_id}",
                f"{occurred_date}T23:59:59Z",
                json.dumps(payload, ensure_ascii=False),
                json.dumps(
                    ["SIMULATED_COMPETITION", "ESTIMATED_PRIZE"]
                ),
            ),
        )

    @staticmethod
    def _record_competition_individual_awards(
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        season_id: str,
        competition: str,
        awarded_on: str,
    ) -> None:
        event_key = f"season-awards:{season_id}:{competition}"
        if connection.execute(
            """
            SELECT 1 FROM career_events
            WHERE user_id = ? AND slot = ? AND idempotency_key = ?
            """,
            (user_id, slot, event_key),
        ).fetchone():
            return
        fixtures = []
        for row in connection.execute(
            """
            SELECT payload_json FROM scheduled_events
            WHERE user_id = ? AND slot = ? AND event_type = 'FIXTURE'
            """,
            (user_id, slot),
        ).fetchall():
            fixture = json.loads(row["payload_json"])
            if (
                fixture.get("catalog_season_id") == season_id
                and fixture.get("competition") == competition
            ):
                fixtures.append(fixture)
        if not fixtures:
            return
        fixture_ids = {fixture.get("fixture_id") for fixture in fixtures}
        results: dict[str, dict[str, Any]] = {}
        for row in connection.execute(
            """
            SELECT payload_json FROM career_events
            WHERE user_id = ? AND slot = ? AND event_type = 'MATCH_RESULT'
            """,
            (user_id, slot),
        ).fetchall():
            result = json.loads(row["payload_json"])
            fixture_id = result.get("fixture_id")
            if (
                result.get("catalog_season_id") == season_id
                and result.get("competition") == competition
                and result.get("source_event_type") == "FIXTURE"
                and fixture_id in fixture_ids
            ):
                results[fixture_id] = result
        if fixture_ids != set(results):
            return
        rows = connection.execute(
            """
            SELECT player_id, player_name, club_id, position, age,
                appearances, minutes, goals, assists, saves, rating_total
            FROM career_season_player_stats
            WHERE user_id = ? AND slot = ? AND season_id = ?
                AND competition = ? AND appearances > 0
            """,
            (user_id, slot, season_id, competition),
        ).fetchall()
        if not rows:
            return
        players = [dict(row) for row in rows]
        for player in players:
            player["average_rating"] = round(
                player["rating_total"] / player["appearances"], 2
            )

        def choose(
            candidates: list[dict[str, Any]],
            category: str,
            score_key: Any,
        ) -> dict[str, Any] | None:
            if not candidates:
                return None
            winner = max(
                candidates,
                key=lambda player: (
                    score_key(player),
                    player["appearances"],
                    player["player_name"],
                ),
            )
            return {
                "category": category,
                "winner_id": winner["player_id"],
                "winner_name": winner["player_name"],
                "stats": {
                    "appearances": winner["appearances"],
                    "minutes": winner["minutes"],
                    "goals": winner["goals"],
                    "assists": winner["assists"],
                    "saves": winner["saves"],
                    "average_rating": winner["average_rating"],
                    "position": winner["position"],
                    "origin": "SIMULATED",
                },
            }

        awards: list[dict[str, Any]] = []
        category_specs = [
            (
                "BEST_PLAYER",
                players,
                lambda player: player["average_rating"]
                + min(2.0, (player["goals"] + player["assists"]) * 0.1),
            ),
            ("TOP_SCORER", players, lambda player: player["goals"]),
            ("ASSIST_LEADER", players, lambda player: player["assists"]),
            (
                "BREAKTHROUGH_PLAYER",
                [player for player in players if player["age"] is not None and player["age"] <= 21],
                lambda player: player["average_rating"]
                + min(2.0, (player["goals"] + player["assists"]) * 0.1),
            ),
            (
                "BEST_GOALKEEPER",
                [
                    player for player in players
                    if isinstance(player["position"], str)
                    and any(token in player["position"].casefold()
                            for token in ("goleiro", "goalkeeper", "keeper"))
                ],
                lambda player: player["average_rating"] + player["saves"] * 0.05,
            ),
            (
                "BEST_DEFENDER",
                [
                    player for player in players
                    if isinstance(player["position"], str)
                    and any(token in player["position"].casefold()
                            for token in ("defens", "zague", "back"))
                ],
                lambda player: player["average_rating"]
                + (player["goals"] + player["assists"]) * 0.05,
            ),
            (
                "BEST_MIDFIELDER",
                [
                    player for player in players
                    if isinstance(player["position"], str)
                    and any(token in player["position"].casefold()
                            for token in ("meio", "midfield", "midfielder"))
                ],
                lambda player: player["average_rating"]
                + (player["goals"] + player["assists"]) * 0.05,
            ),
            (
                "BEST_ATTACKER",
                [
                    player for player in players
                    if isinstance(player["position"], str)
                    and any(token in player["position"].casefold()
                            for token in ("ataque", "forward", "striker", "ponta"))
                ],
                lambda player: player["average_rating"]
                + (player["goals"] + player["assists"]) * 0.1,
            ),
        ]
        for category, candidates, score_key in category_specs:
            award = choose(candidates, category, score_key)
            if award is not None:
                awards.append(award)

        position_groups = (
            ("GOALKEEPER", 1, ("goleiro", "goalkeeper", "keeper", "gk")),
            ("DEFENDER", 4, ("defens", "zague", "back", "defender")),
            ("MIDFIELDER", 3, ("meio", "midfield", "midfielder")),
            ("ATTACKER", 3, ("ataque", "forward", "striker", "ponta")),
        )
        selected_ids: set[str] = set()
        season_lineup: list[dict[str, Any]] = []
        selection_score = lambda player: player["average_rating"] + min(
            2.0, (player["goals"] + player["assists"]) * 0.1
        )
        for _, quota, keywords in position_groups:
            candidates = [
                player for player in players
                if player["player_id"] not in selected_ids
                and isinstance(player["position"], str)
                and any(
                    keyword in player["position"].casefold()
                    for keyword in keywords
                )
            ]
            for player in sorted(
                candidates,
                key=lambda item: (
                    selection_score(item),
                    item["appearances"],
                    item["player_name"],
                ),
                reverse=True,
            )[:quota]:
                selected_ids.add(player["player_id"])
                season_lineup.append(player)
        if len(season_lineup) < min(11, len(players)):
            remaining = [
                player for player in players
                if player["player_id"] not in selected_ids
            ]
            for player in sorted(
                remaining,
                key=lambda item: (
                    selection_score(item),
                    item["appearances"],
                    item["player_name"],
                ),
                reverse=True,
            )[:11 - len(season_lineup)]:
                selected_ids.add(player["player_id"])
                season_lineup.append(player)
        if len(season_lineup) >= 11:
            awards.append(
                {
                    "category": "TEAM_OF_SEASON",
                    "winner_id": f"team-of-season:{season_id}:{competition}",
                    "winner_name": "Seleção da temporada",
                    "stats": {
                        "formation": "4-3-3 estimado",
                        "players": [
                            {
                                "player_id": player["player_id"],
                                "name": player["player_name"],
                                "position": player["position"],
                                "average_rating": player["average_rating"],
                                "goals": player["goals"],
                                "assists": player["assists"],
                            }
                            for player in season_lineup
                        ],
                        "origin": "SIMULATED",
                    },
                }
            )

        coach_records: dict[str, dict[str, Any]] = {}
        for result in results.values():
            records = result.get("coach_records", {})
            if not isinstance(records, dict):
                continue
            for side, goals_for, goals_against in (
                ("home", result.get("home_goals"), result.get("away_goals")),
                ("away", result.get("away_goals"), result.get("home_goals")),
            ):
                record = records.get(side)
                club_id = result.get(f"{side}_club_id")
                if (
                    not isinstance(record, dict)
                    or not isinstance(club_id, str)
                    or isinstance(goals_for, bool)
                    or not isinstance(goals_for, int)
                    or isinstance(goals_against, bool)
                    or not isinstance(goals_against, int)
                ):
                    continue
                coach_id = record.get("coach_id")
                if not isinstance(coach_id, str) or not coach_id:
                    if record.get("origin") != "USER_CONTROLLED":
                        continue
                    coach_id = f"user-manager:{club_id}"
                summary = coach_records.setdefault(
                    coach_id,
                    {
                        "club_id": club_id,
                        "matches": 0,
                        "wins": 0,
                        "draws": 0,
                        "losses": 0,
                    },
                )
                summary["matches"] += 1
                if goals_for > goals_against:
                    summary["wins"] += 1
                elif goals_for == goals_against:
                    summary["draws"] += 1
                else:
                    summary["losses"] += 1
        if coach_records:
            winner_id, winner = max(
                coach_records.items(),
                key=lambda item: (
                    (item[1]["wins"] * 3 + item[1]["draws"])
                    / item[1]["matches"],
                    item[1]["wins"],
                    item[0],
                ),
            )
            awards.append(
                {
                    "category": "BEST_COACH",
                    "winner_id": winner_id,
                    "winner_name": (
                        f"Técnico do {CareerStore._world_club_name(connection, winner['club_id'])}"
                    ),
                    "stats": {
                        **winner,
                        "points_per_match": round(
                            (winner["wins"] * 3 + winner["draws"])
                            / winner["matches"],
                            2,
                        ),
                        "origin": "SIMULATED",
                    },
                }
            )
        if not awards:
            return
        for award in awards:
            connection.execute(
                """
                INSERT INTO career_individual_awards (
                    user_id, slot, season_id, competition, category,
                    winner_id, winner_name, stats_json, awarded_on
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    slot,
                    season_id,
                    competition,
                    award["category"],
                    award["winner_id"],
                    award["winner_name"],
                    json.dumps(award["stats"], ensure_ascii=False),
                    awarded_on,
                ),
            )
        payload = {
            "title": f"Premiações individuais · {competition}",
            "season_id": season_id,
            "competition": competition,
            "awards": awards,
            "origin": "SIMULATED",
        }
        connection.execute(
            """
            INSERT INTO career_events (
                id, user_id, slot, idempotency_key, event_type,
                occurred_at, payload_json, reason_codes_json
            ) VALUES (?, ?, ?, ?, 'SEASON_AWARDS', ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                user_id,
                slot,
                event_key,
                f"{awarded_on}T23:59:57Z",
                json.dumps(payload, ensure_ascii=False),
                json.dumps(["SIMULATED_SEASON_AWARDS"]),
            ),
        )
        CareerStore._append_world_news(
            connection,
            user_id,
            slot,
            event_key,
            awarded_on,
            " ".join(
                f"{award['category'].replace('_', ' ').title()}: "
                f"{award['winner_name']}."
                for award in awards
            ),
            "premiações individuais",
            None,
            payload,
        )

    @staticmethod
    def _verified_stamina_rating(
        connection: sqlite3.Connection, player_id: str, as_of_date: str
    ) -> dict[str, Any] | None:
        return CareerStore._verified_player_rating(
            connection, player_id, "stamina_rating", as_of_date
        )

    @staticmethod
    def _verified_player_rating(
        connection: sqlite3.Connection,
        player_id: str,
        field: str,
        as_of_date: str,
    ) -> dict[str, Any] | None:
        existing_tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if not {"entity_values", "data_sources", "world_entities"} <= existing_tables:
            return None
        rows = connection.execute(
            """
            SELECT entity_values.value_json, entity_values.origin,
                entity_values.confidence, entity_values.source_date,
                entity_values.last_checked, entity_values.valid_from,
                entity_values.valid_to, data_sources.name AS source,
                data_sources.url AS source_url, data_sources.license
            FROM entity_values
            JOIN world_entities ON world_entities.id = entity_values.entity_id
            JOIN data_sources ON data_sources.id = entity_values.source_id
            WHERE entity_values.entity_id = ?
                AND entity_values.field = ?
                AND world_entities.kind = 'player'
                AND entity_values.valid_from <= ?
                AND (entity_values.valid_to IS NULL OR entity_values.valid_to >= ?)
                AND entity_values.source_date <= ?
            ORDER BY entity_values.confidence DESC,
                entity_values.valid_from DESC, entity_values.source_date DESC
            """,
            (player_id, field, as_of_date, as_of_date, as_of_date),
        ).fetchall()
        for row in rows:
            verified = verified_rating_from_source(
                field,
                row["value_json"],
                row["origin"],
                row["confidence"],
                row["source"],
                row["source_url"],
                row["license"],
                row["source_date"],
                row["last_checked"],
            )
            if verified is not None:
                return verified
        return None

    @staticmethod
    def _technical_ratings(
        connection: sqlite3.Connection,
        player_id: str,
        save_seed: str,
        as_of_date: str,
    ) -> tuple[dict[str, int], dict[str, str]]:
        ratings: dict[str, int] = {}
        origins: dict[str, str] = {}
        for skill in MatchEngine.PLAYER_ATTRIBUTES:
            verified = CareerStore._verified_player_rating(
                connection, player_id, f"{skill}_rating", as_of_date
            )
            if verified is not None:
                ratings[skill] = verified["value"]
                origins[skill] = "REAL"
                continue
            digest = hashlib.sha256(
                f"{save_seed}:{player_id}:technical-profile-v1:{skill}".encode("utf-8")
            ).digest()
            ratings[skill] = 35 + int.from_bytes(digest[:4], "big") % 56
            origins[skill] = "SIMULATED"
        return ratings, origins

    @staticmethod
    def _world_player_name(
        connection: sqlite3.Connection, player_id: str
    ) -> str | None:
        table_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'world_entities'"
        ).fetchone()
        if table_exists is None:
            return None
        has_entities = connection.execute(
            """
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'world_entities'
            """
        ).fetchone()
        if has_entities is None:
            return None
        player = connection.execute(
            """
            SELECT name FROM world_entities
            WHERE id = ? AND kind = 'player'
            """,
            (player_id,),
        ).fetchone()
        return player["name"] if player else None

    @staticmethod
    def _world_player_age(
        connection: sqlite3.Connection, player_id: str, as_of_date: str
    ) -> int | None:
        table_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'entity_values'"
        ).fetchone()
        if table_exists is None:
            return None
        rows = connection.execute(
            """
            SELECT value_json FROM entity_values
            WHERE entity_id = ? AND field = 'date_of_birth' AND origin = 'REAL'
                AND valid_from <= ? AND source_date <= ?
                AND (valid_to IS NULL OR valid_to >= ?)
            ORDER BY source_date DESC, valid_from DESC
            """,
            (player_id, as_of_date, as_of_date, as_of_date),
        ).fetchall()
        for row in rows:
            try:
                birth_date = date.fromisoformat(json.loads(row["value_json"]))
                current_date = date.fromisoformat(as_of_date)
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            age = current_date.year - birth_date.year - (
                (current_date.month, current_date.day)
                < (birth_date.month, birth_date.day)
            )
            if 0 <= age <= 100:
                return age
        return None

    def _load_match_roster(
        self,
        connection: sqlite3.Connection,
        user_id: str,
        slot: int,
        player_ids: list[str],
        save_seed: str,
        as_of_date: str,
    ) -> list[dict[str, Any]]:
        roster: list[dict[str, Any]] = []
        for player_id in player_ids:
            state = connection.execute(
                """
                SELECT career_player_conditions.player_id,
                career_player_conditions.fitness,
                career_player_conditions.stamina_rating,
                career_player_conditions.rating_origin,
                career_player_conditions.rating_source,
                career_player_conditions.rating_license,
                career_player_conditions.rating_confidence,
                career_player_conditions.injury_type,
                career_player_conditions.injury_return_date,
                career_player_conditions.long_term_rating_penalty,
                career_player_conditions.competitive_rhythm,
                career_player_conditions.development_rating,
                career_player_conditions.rehab_until_date,
                career_player_conditions.rehab_started_date,
                career_player_careers.retired_at,
                career_player_careers.appearances,
                career_player_careers.wins,
                career_player_careers.draws,
                career_player_careers.recent_form
                FROM career_player_conditions
                LEFT JOIN career_player_careers
                    ON career_player_careers.user_id = career_player_conditions.user_id
                    AND career_player_careers.slot = career_player_conditions.slot
                    AND career_player_careers.player_id = career_player_conditions.player_id
                WHERE career_player_conditions.user_id = ?
                    AND career_player_conditions.slot = ?
                    AND career_player_conditions.player_id = ?
                """,
                (user_id, slot, player_id),
            ).fetchone()
            if state is None:
                retirement = connection.execute(
                    """
                    SELECT retired_at, appearances, wins, draws, recent_form
                    FROM career_player_careers
                    WHERE user_id = ? AND slot = ? AND player_id = ?
                    """,
                    (user_id, slot, player_id),
                ).fetchone()
                if (
                    retirement
                    and retirement["retired_at"] is not None
                    and retirement["retired_at"] <= as_of_date
                ):
                    continue
                verified_rating = self._verified_stamina_rating(
                    connection, player_id, as_of_date
                )
                if verified_rating is None:
                    digest = hashlib.sha256(
                        f"{save_seed}:{player_id}:stamina-profile-v1".encode("utf-8")
                    ).digest()
                    stamina_rating = 45 + int.from_bytes(digest[:4], "big") % 41
                    rating_origin = "SIMULATED"
                    rating_source = "Perfil físico simulado da carreira"
                    rating_license = None
                    rating_confidence = None
                else:
                    stamina_rating = verified_rating["value"]
                    rating_origin = verified_rating["origin"]
                    rating_source = verified_rating["source"]
                    rating_license = verified_rating["license"]
                    rating_confidence = verified_rating["confidence"]
                connection.execute(
                    """
                    INSERT INTO career_player_conditions (
                        user_id, slot, player_id, fitness, stamina_rating,
                        rating_origin, rating_source, rating_license,
                        rating_confidence
                    ) VALUES (?, ?, ?, 100, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        slot,
                        player_id,
                        stamina_rating,
                        rating_origin,
                        rating_source,
                        rating_license,
                        rating_confidence,
                    ),
                )
                state = {
                    "player_id": player_id,
                    "fitness": 100.0,
                    "stamina_rating": stamina_rating,
                    "rating_origin": rating_origin,
                    "rating_source": rating_source,
                    "rating_license": rating_license,
                    "rating_confidence": rating_confidence,
                    "injury_type": None,
                    "injury_return_date": None,
                    "long_term_rating_penalty": 0.0,
                    "competitive_rhythm": 100.0,
                    "development_rating": 0.0,
                    "rehab_until_date": None,
                    "rehab_started_date": None,
                    "retired_at": None,
                    "appearances": retirement["appearances"] if retirement else 0,
                    "wins": retirement["wins"] if retirement else 0,
                    "draws": retirement["draws"] if retirement else 0,
                    "recent_form": (
                        retirement["recent_form"] if retirement else 50.0
                    ),
                }
            else:
                state = dict(state)
            if (
                state["retired_at"] is not None
                and state["retired_at"] <= as_of_date
            ):
                continue
            if (
                state["injury_return_date"] is not None
                and state["injury_return_date"] > as_of_date
            ):
                continue
            role_row = connection.execute(
                """
                SELECT role FROM career_player_roles
                WHERE user_id = ? AND slot = ? AND player_id = ?
                """,
                (user_id, slot, player_id),
            ).fetchone()
            technical_ratings, technical_origins = self._technical_ratings(
                connection, player_id, save_seed, as_of_date
            )
            player_name = self._world_player_name(connection, player_id)
            technical_ratings, technical_origins = apply_hidden_specialty(
                player_id, player_name, technical_ratings, technical_origins
            )
            youth = connection.execute(
                """
                SELECT age, potential, technical_rating, discovered_on, position
                FROM career_world_youth
                WHERE user_id = ? AND slot = ? AND player_id = ?
                """,
                (user_id, slot, player_id),
            ).fetchone()
            position = youth["position"] if youth is not None else None
            membership_table = connection.execute(
                """
                SELECT 1 FROM sqlite_master
                WHERE type = 'table' AND name = 'squad_memberships'
                """
            ).fetchone()
            if membership_table is not None:
                membership_position = connection.execute(
                    """
                    SELECT position FROM squad_memberships
                    WHERE player_id = ? AND valid_from <= ?
                        AND (valid_to IS NULL OR valid_to >= ?)
                    ORDER BY source_date DESC, valid_from DESC
                    LIMIT 1
                    """,
                    (player_id, as_of_date, as_of_date),
                ).fetchone()
                if membership_position is not None:
                    position = membership_position["position"]
            if youth is not None:
                youth_offsets = {
                    "passing": 1,
                    "creativity": 2,
                    "finishing": 3,
                    "defending": 4,
                    "pace": 5,
                    "strength": 6,
                    "balance": 7,
                    "dribbling": 8,
                    "long_shots": 9,
                    "penalties": 10,
                    "composure": 11,
                }
                technical_ratings = {
                    skill: max(
                        1,
                        min(
                            100,
                            youth["technical_rating"]
                            + stable_number(
                                save_seed,
                                f"{player_id}:{skill}:rating",
                                9,
                            )
                            - 4,
                        ),
                    )
                    for skill in MatchEngine.PLAYER_ATTRIBUTES
                }
                technical_origins = {
                    skill: "SIMULATED" for skill in MatchEngine.PLAYER_ATTRIBUTES
                }
                technical_ratings = {
                    skill: max(1, min(100, value + youth_offsets[skill] - 6))
                    for skill, value in technical_ratings.items()
                }
            development_rating = float(state.get("development_rating", 0.0))
            if development_rating:
                technical_ratings = {
                    skill: max(1, min(100, round(rating + development_rating)))
                    for skill, rating in technical_ratings.items()
                }
            penalty_priority = has_guaranteed_penalty_specialty(player_name)
            penalty = state["long_term_rating_penalty"]
            if penalty:
                technical_ratings = {
                    skill: max(1, round(rating * (1 - penalty)))
                    for skill, rating in technical_ratings.items()
                }
            rehab_progress = 1.0
            rehab_until_date = state.get("rehab_until_date")
            rehab_start_date = state.get("rehab_started_date")
            if rehab_until_date and rehab_start_date and as_of_date < rehab_until_date:
                total_rehab_days = max(
                    1,
                    (
                        date.fromisoformat(rehab_until_date)
                        - date.fromisoformat(rehab_start_date)
                    ).days,
                )
                elapsed_rehab_days = max(
                    0,
                    (
                        date.fromisoformat(as_of_date)
                        - date.fromisoformat(rehab_start_date)
                    ).days,
                )
                rehab_progress = min(
                    1.0, elapsed_rehab_days / total_rehab_days
                )
                technical_ratings = {
                    skill: max(1, round(rating * (0.88 + 0.12 * rehab_progress)))
                    for skill, rating in technical_ratings.items()
                }
            if penalty_priority:
                technical_ratings["penalties"] = 100
            professionalism_digest = hashlib.sha256(
                f"{save_seed}:{player_id}:professionalism-v1".encode("utf-8")
            ).digest()
            appearances = state.get("appearances", 0)
            wins = state.get("wins", 0)
            draws = state.get("draws", 0)
            recent_form = state.get("recent_form", 50.0)
            if recent_form is None:
                recent_form = 50.0
            if appearances and recent_form == 50:
                recent_form = (wins + draws * 0.5) / appearances * 100
            roster.append(
                {
                    **dict(state),
                    "role": role_row["role"] if role_row else "balanced",
                    "age": (
                        youth["age"]
                        + date.fromisoformat(as_of_date).year
                        - date.fromisoformat(youth["discovered_on"]).year
                        if youth is not None
                        else self._world_player_age(
                            connection, player_id, as_of_date
                        )
                    ),
                    "potential_rating": (
                        youth["potential"] if youth is not None else None
                    ),
                    "position": position,
                    "professionalism": 20 + int.from_bytes(
                        professionalism_digest[:4], "big"
                    ) % 81,
                    "recent_form": max(0.0, min(100.0, float(recent_form))),
                    "technical_ratings": technical_ratings,
                    "technical_origins": technical_origins,
                    "penalty_priority": penalty_priority,
                    "long_term_rating_penalty": penalty,
                    "competitive_rhythm": float(
                        state.get("competitive_rhythm", 100.0)
                    ),
                    "development_rating": development_rating,
                    "rehab_progress": round(rehab_progress, 3),
                    "minutes_limit": round(30 + rehab_progress * 60),
                }
            )
        return roster

    def get_calendar(self, user_id: str, slot: int) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT season_start, current_day, club_id, catalog_season_id FROM saves
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            current_date = self._date_for_day(
                save["season_start"], save["current_day"]
            ).isoformat()
            upcoming = connection.execute(
                """
                SELECT event_key, event_type, due_date, payload_json
                FROM scheduled_events
                WHERE user_id = ? AND slot = ? AND status = 'scheduled'
                    AND due_date >= ?
                ORDER BY due_date, event_key
                """,
                (user_id, slot, current_date),
            ).fetchall()
            fixture_count = connection.execute(
                """
                SELECT COUNT(*) FROM scheduled_events
                WHERE user_id = ? AND slot = ?
                    AND event_type IN ('FIXTURE', 'FRIENDLY')
                """,
                (user_id, slot),
            ).fetchone()[0]
            recent = connection.execute(
                """
                SELECT id, event_type, occurred_at, payload_json, reason_codes_json
                FROM career_events
                WHERE user_id = ? AND slot = ?
                ORDER BY occurred_at DESC, rowid DESC
                LIMIT 20
                """,
                (user_id, slot),
            ).fetchall()
            player_conditions: list[dict[str, Any]] = []
            individual_awards: list[dict[str, Any]] = []
            if save["catalog_season_id"]:
                player_conditions = [
                    dict(row)
                    for row in connection.execute(
                        """
                        SELECT DISTINCT world_entities.id AS player_id,
                            world_entities.name, career_player_conditions.fitness,
                            career_player_conditions.competitive_rhythm,
                            career_player_conditions.rating_origin,
                            career_player_conditions.injury_type,
                            career_player_conditions.injury_return_date,
                            career_player_conditions.rehab_until_date,
                            career_player_conditions.long_term_rating_penalty,
                            career_player_careers.retired_at,
                            career_player_conditions.last_played_date,
                            career_player_conditions.matches_played,
                            career_player_conditions.total_minutes
                        FROM career_player_conditions
                        JOIN world_entities
                            ON world_entities.id = career_player_conditions.player_id
                        JOIN squad_memberships
                            ON squad_memberships.player_id = world_entities.id
                        LEFT JOIN career_player_careers
                            ON career_player_careers.user_id =
                                career_player_conditions.user_id
                            AND career_player_careers.slot =
                                career_player_conditions.slot
                            AND career_player_careers.player_id =
                                career_player_conditions.player_id
                        WHERE career_player_conditions.user_id = ?
                            AND career_player_conditions.slot = ?
                            AND squad_memberships.season_id = ?
                            AND squad_memberships.club_id = ?
                        ORDER BY career_player_conditions.fitness, world_entities.name
                        """,
                        (
                            user_id,
                            slot,
                            save["catalog_season_id"],
                            save["club_id"],
                        ),
                    ).fetchall()
                ]
            individual_awards = [
                {
                    "season_id": row["season_id"],
                    "competition": row["competition"],
                    "category": row["category"],
                    "winner_id": row["winner_id"],
                    "winner_name": row["winner_name"],
                    "stats": json.loads(row["stats_json"]),
                    "awarded_on": row["awarded_on"],
                    "origin": "SIMULATED",
                }
                for row in connection.execute(
                    """
                    SELECT season_id, competition, category, winner_id,
                        winner_name, stats_json, awarded_on
                    FROM career_individual_awards
                    WHERE user_id = ? AND slot = ?
                    ORDER BY awarded_on DESC, competition, category
                    """,
                    (user_id, slot),
                ).fetchall()
            ]
        upcoming_events: list[dict[str, Any]] = []
        for event in upcoming:
            payload = json.loads(event["payload_json"])
            if event["event_type"] in {"FIXTURE", "FRIENDLY"} and save["club_id"] not in {
                payload.get("home_club_id"),
                payload.get("away_club_id"),
            }:
                continue
            upcoming_events.append(
                {
                    "event_key": event["event_key"],
                    "event_type": event["event_type"],
                    "due_date": event["due_date"],
                    "payload": payload,
                }
            )
            if len(upcoming_events) == 50:
                break

        return {
            "current_day": save["current_day"],
            "current_date": current_date,
            "has_fixture_events": fixture_count > 0,
            "upcoming_events": upcoming_events,
            "recent_events": [
                {
                    "id": event["id"],
                    "event_type": event["event_type"],
                    "occurred_at": event["occurred_at"],
                    "payload": json.loads(event["payload_json"]),
                    "reason_codes": json.loads(event["reason_codes_json"]),
                }
                for event in reversed(recent)
            ],
            "player_conditions": player_conditions,
            "individual_awards": individual_awards,
        }

    def get_competition_results(
        self,
        user_id: str,
        slot: int,
        season_id: str,
        competition: str | None = None,
    ) -> list[dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(season_id, str) or not season_id.strip():
            raise StoreError(400, "Temporada da competição inválida.")
        with self._connect() as connection:
            save = connection.execute(
                """
                SELECT catalog_season_id FROM saves
                WHERE user_id = ? AND slot = ?
                """,
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            if save["catalog_season_id"] != season_id:
                scheduled_fixtures = connection.execute(
                    """
                    SELECT payload_json FROM scheduled_events
                    WHERE user_id = ? AND slot = ? AND event_type = 'FIXTURE'
                    """,
                    (user_id, slot),
                ).fetchall()
                season_belongs_to_save = any(
                    json.loads(row["payload_json"]).get("catalog_season_id")
                    == season_id
                    for row in scheduled_fixtures
                )
                if not season_belongs_to_save:
                    raise StoreError(
                        409, "A temporada não pertence a esta carreira."
                    )
            events = connection.execute(
                """
                SELECT occurred_at, payload_json FROM career_events
                WHERE user_id = ? AND slot = ? AND event_type = 'MATCH_RESULT'
                ORDER BY occurred_at, rowid
                """,
                (user_id, slot),
            ).fetchall()
        results: list[dict[str, Any]] = []
        for event in events:
            payload = json.loads(event["payload_json"])
            if (
                payload.get("catalog_season_id") != season_id
                or payload.get("source_event_type") != "FIXTURE"
                or (
                    competition is not None
                    and payload.get("competition") != competition
                )
            ):
                continue
            results.append(
                {
                    "home_club_id": payload.get("home_club_id"),
                    "away_club_id": payload.get("away_club_id"),
                    "home_goals": payload.get("home_goals"),
                    "away_goals": payload.get("away_goals"),
                    "occurred_at": event["occurred_at"],
                }
            )
        return results

    def get_serie_c_quadrangular(
        self, user_id: str, slot: int, season_id: str
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not isinstance(season_id, str) or not season_id.strip():
            raise StoreError(400, "Temporada da competição inválida.")
        with self._connect() as connection:
            scheduled = connection.execute(
                """
                SELECT payload_json FROM scheduled_events
                WHERE user_id = ? AND slot = ? AND event_type = 'FIXTURE'
                """,
                (user_id, slot),
            ).fetchall()
            fixtures_by_group: dict[str, list[dict[str, Any]]] = {}
            for row in scheduled:
                payload = json.loads(row["payload_json"])
                if (
                    payload.get("catalog_season_id") == season_id
                    and payload.get("phase") == "SERIE_C_QUADRANGULAR"
                    and payload.get("group") in {"A", "B"}
                ):
                    fixtures_by_group.setdefault(payload["group"], []).append(
                        payload
                    )
            if not fixtures_by_group:
                return {
                    "available": False,
                    "reason": "Os quadrangulares da Série C ainda não foram agendados.",
                    "origin": "SIMULATED",
                }
            results_rows = connection.execute(
                """
                SELECT payload_json FROM career_events
                WHERE user_id = ? AND slot = ? AND event_type = 'MATCH_RESULT'
                """,
                (user_id, slot),
            ).fetchall()

        results_by_fixture = {}
        for row in results_rows:
            result = json.loads(row["payload_json"])
            if result.get("catalog_season_id") == season_id:
                results_by_fixture[result.get("fixture_id")] = result

        groups: list[dict[str, Any]] = []
        tables: dict[str, dict[str, Any]] = {}
        complete = set(fixtures_by_group) == {"A", "B"}
        for group in ("A", "B"):
            fixtures = fixtures_by_group.get(group, [])
            if not fixtures:
                complete = False
                continue
            clubs = {
                payload[f"{side}_club_id"]: {
                    "id": payload[f"{side}_club_id"],
                    "name": payload[f"{side}_club_name"],
                }
                for payload in fixtures
                for side in ("home", "away")
            }
            fixture_ids = {payload["fixture_id"] for payload in fixtures}
            match_results = [
                {
                    "home_club_id": result["home_club_id"],
                    "away_club_id": result["away_club_id"],
                    "home_goals": result["home_goals"],
                    "away_goals": result["away_goals"],
                }
                for fixture_id in fixture_ids
                if (result := results_by_fixture.get(fixture_id)) is not None
            ]
            table = build_standings(list(clubs.values()), match_results)
            tables[group] = table
            group_complete = len(match_results) == len(fixtures)
            complete = complete and group_complete
            groups.append(
                {
                    "group": group,
                    "table": table["table"],
                    "played_matches": len(match_results),
                    "fixtures_total": len(fixtures),
                    "complete": group_complete,
                }
            )
        promoted = (
            serie_c_quadrangular_promoted(tables)
            if complete
            else []
        )
        fixtures_total = sum(
            len(fixtures) for fixtures in fixtures_by_group.values()
        )
        played_matches = sum(
            group["played_matches"] for group in groups
        )
        return {
            "available": True,
            "complete": complete,
            "groups": groups,
            "promoted": promoted,
            "played_matches": played_matches,
            "fixtures_total": fixtures_total,
            "origin": "SIMULATED",
            "rules_confidence": "MEDIUM",
        }

    def append_event(
        self,
        user_id: str,
        slot: int,
        idempotency_key: str,
        event_type: str,
        occurred_at: str,
        payload: dict[str, Any],
        reason_codes: list[str] | None = None,
        actor_id: str | None = None,
    ) -> dict[str, Any]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        if not idempotency_key.strip() or len(idempotency_key) > 160:
            raise StoreError(400, "A chave de idempotência é obrigatória.")
        if not event_type.strip() or not occurred_at.strip():
            raise StoreError(400, "Tipo e data do evento são obrigatórios.")
        if not isinstance(payload, dict) or (
            reason_codes is not None
            and any(not isinstance(code, str) or not code.strip() for code in reason_codes)
        ):
            raise StoreError(400, "Payload e códigos de motivo possuem formato inválido.")
        try:
            payload_json = json.dumps(payload, ensure_ascii=False, allow_nan=False)
            reason_codes_json = json.dumps(reason_codes or [], ensure_ascii=False)
        except (TypeError, ValueError) as error:
            raise StoreError(400, "O conteúdo do evento não pode ser serializado.") from error

        with self._connect() as connection:
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            event_id = str(uuid.uuid4())
            result = connection.execute(
                """
                INSERT INTO career_events (
                    id, user_id, slot, idempotency_key, event_type,
                    occurred_at, actor_id, payload_json, reason_codes_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (user_id, slot, idempotency_key) DO NOTHING
                """,
                (
                    event_id,
                    user_id,
                    slot,
                    idempotency_key,
                    event_type.strip(),
                    occurred_at,
                    actor_id,
                    payload_json,
                    reason_codes_json,
                ),
            )
            event = connection.execute(
                """
                SELECT id, idempotency_key, event_type, occurred_at, actor_id,
                    payload_json, reason_codes_json, created_at
                FROM career_events
                WHERE user_id = ? AND slot = ? AND idempotency_key = ?
                """,
                (user_id, slot, idempotency_key),
            ).fetchone()
        return {
            "id": event["id"],
            "idempotency_key": event["idempotency_key"],
            "event_type": event["event_type"],
            "occurred_at": event["occurred_at"],
            "actor_id": event["actor_id"],
            "payload": json.loads(event["payload_json"]),
            "reason_codes": json.loads(event["reason_codes_json"]),
            "created_at": event["created_at"],
            "duplicate": result.rowcount == 0,
        }

    def list_events(self, user_id: str, slot: int) -> list[dict[str, Any]]:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            save = connection.execute(
                "SELECT 1 FROM saves WHERE user_id = ? AND slot = ?",
                (user_id, slot),
            ).fetchone()
            if save is None:
                raise StoreError(404, "Save não encontrado.")
            events = connection.execute(
                """
                SELECT id, idempotency_key, event_type, occurred_at, actor_id,
                    payload_json, reason_codes_json, created_at
                FROM career_events
                WHERE user_id = ? AND slot = ?
                ORDER BY created_at, rowid
                """,
                (user_id, slot),
            ).fetchall()
        return [
            {
                "id": event["id"],
                "idempotency_key": event["idempotency_key"],
                "event_type": event["event_type"],
                "occurred_at": event["occurred_at"],
                "actor_id": event["actor_id"],
                "payload": json.loads(event["payload_json"]),
                "reason_codes": json.loads(event["reason_codes_json"]),
                "created_at": event["created_at"],
            }
            for event in events
        ]

    def delete_save(self, user_id: str, slot: int) -> None:
        if not 1 <= slot <= SLOT_COUNT:
            raise StoreError(400, "Slot inválido.")
        with self._connect() as connection:
            result = connection.execute(
                "DELETE FROM saves WHERE user_id = ? AND slot = ?", (user_id, slot)
            )
            if result.rowcount == 0:
                raise StoreError(404, "Este slot já está vazio.")
