import logging
import os

from sqlalchemy import create_engine, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from services.database_password import parse_database_url
from services.tcgdex_languages import (
    SUPPORTED_TCGDEX_LANGUAGES,
    has_lang_suffix,
    normalize_tcgdex_sync_languages,
    strip_lang_suffix,
)

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://pokemon:changeme@localhost:5432/pokemon_tcg"
)

engine_kwargs = {"pool_pre_ping": True}
if not DATABASE_URL.startswith("sqlite"):
    engine_kwargs.update({"pool_size": 10, "max_overflow": 20})
engine = create_engine(parse_database_url(DATABASE_URL), **engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()
logger = logging.getLogger(__name__)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def release_idle_connection(db) -> None:
    """Hand a read-only session's connection back to the pool before slow work.

    A session keeps its connection from its first query until the transaction
    ends, so a request that reads, then waits seconds on the network or the
    CPU, holds a pooled connection idle the whole time; enough of those at once
    empty the pool and every other request waits. Ends the transaction only
    when the session has no pending object changes (``new``/``dirty``/
    ``deleted``), so it never commits an unflushed change. Work that was
    already flushed is not detected: ``autoflush`` is off, so this is safe for
    its current callers, but a caller that flushes explicitly must not release
    changes it still needs to roll back. Loaded objects stay usable, but the
    commit expires them: the next attribute read re-queries the row, on a
    fresh connection, so a row deleted in the meantime raises
    ``ObjectDeletedError``.
    """
    in_transaction = getattr(db, "in_transaction", None)
    if in_transaction is None or not in_transaction():
        return
    if not (db.new or db.dirty or db.deleted):
        db.commit()


DEFAULT_SETTINGS = {
    "language": "en",
    "price_display": '["trend", "avg", "avg1", "avg7", "avg30", "low"]',
    "price_primary": "trend",
    "portfolio_display_mode": "portfolio_value",
    "multi_user_mode": "false",
    "tcgdex_sync_languages": "en,de",
    "tcgdex_digital_sets_enabled": "true",
    "cross_language_price_fallback": "true",
    "cross_language_image_fallback": "true",
    "debug_mode": "false",
}


def _normalize_tcgdex_sync_languages(value: str | None) -> str:
    """Normalize configured TCGdex sync languages to a stable CSV string."""
    return normalize_tcgdex_sync_languages(value)


def _lang_suffix_regex(column: str = "id") -> str:
    pattern = "_(" + "|".join(lang.replace("-", "\\-") for lang in SUPPORTED_TCGDEX_LANGUAGES) + ")$"
    return f"{column} ~ '{pattern}'"


def _run_migrations(conn):
    """Apply any schema migrations that cannot be handled by create_all."""
    migrations = [
        # Enable accent-insensitive text search on PostgreSQL when permissions allow it.
        # If this fails (for example on restricted hosted DBs), search falls back to
        # portable application-defined normalization in services/text_search.py.
        "CREATE EXTENSION IF NOT EXISTS unaccent",
        # Add abbreviation column to sets table (safe — PostgreSQL IF NOT EXISTS)
        "ALTER TABLE sets ADD COLUMN IF NOT EXISTS abbreviation VARCHAR",
        # Add variant column to collection table
        "ALTER TABLE collection ADD COLUMN IF NOT EXISTS variant VARCHAR",
        # Add binder_type column to binders table
        "ALTER TABLE binders ADD COLUMN IF NOT EXISTS binder_type VARCHAR DEFAULT 'collection'",
        # Drop old collection uniqueness constraints that did not include user,
        # condition, or purchase price and treated NULL variants specially.
        "ALTER TABLE collection DROP CONSTRAINT IF EXISTS uq_collection_card_id",
        "ALTER TABLE collection DROP CONSTRAINT IF EXISTS uq_collection_card_variant",
        # Add is_custom column to cards table
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS is_custom BOOLEAN DEFAULT FALSE",
        "ALTER TABLE sets ADD COLUMN IF NOT EXISTS is_digital BOOLEAN DEFAULT FALSE",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS is_digital BOOLEAN DEFAULT FALSE",
        "CREATE TABLE IF NOT EXISTS currency_rates ("
        "base_currency VARCHAR(3) NOT NULL, "
        "quote_currency VARCHAR(3) NOT NULL, "
        "rate DOUBLE PRECISION NOT NULL CHECK (rate > 0), "
        "provider_date DATE NOT NULL, "
        "synced_at TIMESTAMPTZ NOT NULL, "
        "PRIMARY KEY (base_currency, quote_currency))",
        "CREATE TABLE IF NOT EXISTS currency_metadata ("
        "currency_code VARCHAR(3) PRIMARY KEY, "
        "name VARCHAR NOT NULL, "
        "symbol VARCHAR NOT NULL, "
        "synced_at TIMESTAMPTZ NOT NULL)",
        # Create custom_card_matches table if it doesn't exist (handled by create_all, belt+suspenders)
        """CREATE TABLE IF NOT EXISTS custom_card_matches (
            id SERIAL PRIMARY KEY,
            custom_card_id VARCHAR NOT NULL REFERENCES cards(id),
            api_card_id VARCHAR NOT NULL,
            matched_at TIMESTAMP DEFAULT NOW(),
            status VARCHAR DEFAULT 'pending'
        )""",
        """CREATE TABLE IF NOT EXISTS image_cache (
            id SERIAL PRIMARY KEY,
            image_key VARCHAR UNIQUE NOT NULL,
            data BYTEA NOT NULL,
            content_type VARCHAR DEFAULT 'image/webp',
            cached_at TIMESTAMP DEFAULT NOW()
        )""",
        "CREATE INDEX IF NOT EXISTS idx_image_cache_key ON image_cache(image_key)",
        # v31: Add lang column to collection table (fixed card language per item)
        "ALTER TABLE collection ADD COLUMN IF NOT EXISTS lang VARCHAR DEFAULT 'en'",
        # v31: Add lang column to sets table (tracks which language APIs have this set)
        "ALTER TABLE sets ADD COLUMN IF NOT EXISTS lang VARCHAR DEFAULT 'en'",
        # v31/v48: Drop old broad (card_id, variant, lang) uniqueness. Collection
        # grouping now also depends on user, condition, and purchase price, so a
        # broad DB constraint would block valid separate collection rows.
        "ALTER TABLE collection DROP CONSTRAINT IF EXISTS uq_collection_card_variant",
        "ALTER TABLE collection DROP CONSTRAINT IF EXISTS uq_collection_card_variant_lang",
        # v48: Existing values are audited by harden_collection_variant_constraints
        # before either table is made strict. Ambiguous legacy data must not be
        # silently reclassified into a pricing category.
        "ALTER TABLE collection ALTER COLUMN variant SET DEFAULT 'Normal'",
        "ALTER TABLE product_cards ALTER COLUMN variant SET DEFAULT 'Normal'",
        # v32: Add grade column to collection table (PSA/BGS/CGC grade)
        "ALTER TABLE collection ADD COLUMN IF NOT EXISTS grade VARCHAR DEFAULT 'raw'",
        # v32: Add ebay_app_id to settings table
        "ALTER TABLE settings ADD COLUMN IF NOT EXISTS ebay_app_id VARCHAR",
        # v41: Add Pokemon avatar selection to users
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_id INTEGER",
        # v36: Add tcg_set_id column to sets (original TCGdex ID, separate from composite DB key)
        "ALTER TABLE sets ADD COLUMN IF NOT EXISTS tcg_set_id VARCHAR",
        # v36: Populate tcg_set_id for old-format rows (id has no lang suffix)
        f"""UPDATE sets SET tcg_set_id = id
           WHERE tcg_set_id IS NULL
             AND NOT ({_lang_suffix_regex('id')})""",
        # v36: Drop FK constraint on cards.set_id so sets can use composite key format
        "ALTER TABLE cards DROP CONSTRAINT IF EXISTS cards_set_id_fkey",
        # v36: Delete old merged sets (lang='both') and old single-lang sets without
        #      composite-key format so they get re-fetched in the new format.
        #      Only delete if no composite-key sets exist yet (first migration run).
        f"""DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM sets
                WHERE {_lang_suffix_regex('id')}
                LIMIT 1
            ) THEN
                DELETE FROM sets;
            ELSE
                -- Remove old non-composite sets (lang='both' or plain ID format)
                DELETE FROM sets
                WHERE lang = 'both'
                   OR NOT ({_lang_suffix_regex('id')});
            END IF;
        END$$""",
        # v38: Add release_date column to sets table
        "ALTER TABLE sets ADD COLUMN IF NOT EXISTS release_date VARCHAR",
        # v39: Add tcg_card_id column to cards table (original TCGdex ID, separate from composite DB key)
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS tcg_card_id VARCHAR",
        # v40: Add Cardmarket holo price columns
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_market_holo FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_low_holo FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_trend_holo FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_avg1_holo FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_avg7_holo FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_avg30_holo FLOAT",
        # v40: Add TCGPlayer price columns
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_normal_low FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_normal_mid FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_normal_high FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_normal_market FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_reverse_low FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_reverse_mid FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_reverse_market FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_holo_low FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_holo_mid FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_holo_market FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_first_edition_market FLOAT",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_tcg_usd_to_eur FLOAT",
        # v40: Add variant boolean columns
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS variants_normal BOOLEAN",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS variants_reverse BOOLEAN",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS variants_holo BOOLEAN",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS variants_first_edition BOOLEAN",
        # v41: Change portfolio_snapshots.date from Date to Timestamp (store full UTC datetime)
        # and drop the unique constraint so multiple snapshots per day are allowed
        "ALTER TABLE portfolio_snapshots ALTER COLUMN date TYPE TIMESTAMP USING date::TIMESTAMP",
        "ALTER TABLE portfolio_snapshots DROP CONSTRAINT IF EXISTS portfolio_snapshots_date_key",
        # v42: Add multi-user authentication tables and scoped ownership columns
        """CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            username VARCHAR UNIQUE NOT NULL,
            hashed_password VARCHAR NOT NULL,
            role VARCHAR DEFAULT 'trainer',
            is_active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT NOW()
        )""",
        "ALTER TABLE collection ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
        "CREATE INDEX IF NOT EXISTS idx_collection_grouping ON collection (user_id, card_id, variant, lang, condition, purchase_price)",
        "ALTER TABLE wishlist ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
        "ALTER TABLE wishlist ADD COLUMN IF NOT EXISTS quantity INTEGER DEFAULT 1",
        "UPDATE wishlist SET quantity = 1 WHERE quantity IS NULL OR quantity < 1",
        "UPDATE wishlist SET quantity = 99 WHERE quantity > 99",
        "ALTER TABLE wishlist ALTER COLUMN quantity SET DEFAULT 1",
        "ALTER TABLE wishlist ALTER COLUMN quantity SET NOT NULL",
        "ALTER TABLE wishlist DROP CONSTRAINT IF EXISTS ck_wishlist_quantity_range",
        "ALTER TABLE wishlist ADD CONSTRAINT ck_wishlist_quantity_range CHECK (quantity >= 1 AND quantity <= 99)",
        "ALTER TABLE wishlist DROP CONSTRAINT IF EXISTS wishlist_card_id_key",
        "ALTER TABLE wishlist DROP CONSTRAINT IF EXISTS uq_wishlist_card_id",
        """DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'uq_wishlist_user_card'
            ) THEN
                ALTER TABLE wishlist ADD CONSTRAINT uq_wishlist_user_card UNIQUE (user_id, card_id);
            END IF;
        END$$""",
        "ALTER TABLE binders ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
        "ALTER TABLE product_purchases ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN DEFAULT false",
        # v43: Track when card prices/images/data are copied from another language.
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS price_source_lang VARCHAR",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS image_source_lang VARCHAR",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS data_source_lang VARCHAR",
        # v44: Track price sync attempts independently from general card updates.
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS last_price_sync_attempt_at TIMESTAMP",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS last_price_sync_success_at TIMESTAMP",
        # v45: Manual temporary card image fallback while TCGdex has no image.
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS custom_image_url VARCHAR",
        # v46: Binder icons and exact collection-item binder entries.
        "ALTER TABLE binders ADD COLUMN IF NOT EXISTS icon_pokemon_id INTEGER",
        "ALTER TABLE binder_cards ADD COLUMN IF NOT EXISTS collection_item_id INTEGER REFERENCES collection(id)",
        "ALTER TABLE binders ADD COLUMN IF NOT EXISTS format VARCHAR",
        "ALTER TABLE binders ADD COLUMN IF NOT EXISTS auto_owned_set_id VARCHAR",
        """CREATE UNIQUE INDEX IF NOT EXISTS uq_binders_user_auto_owned_set
           ON binders(user_id, auto_owned_set_id)
           WHERE auto_owned_set_id IS NOT NULL""",
        "ALTER TABLE binder_cards ADD COLUMN IF NOT EXISTS required_quantity INTEGER DEFAULT 1",
        # Optional planned-finish tracking is additive. Existing lists keep
        # card-only requirements; no owned copies or allocations are changed.
        "ALTER TABLE binder_cards ADD COLUMN IF NOT EXISTS required_variant VARCHAR",
        # v47: Store gameplay data for playable-equivalent print matching.
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS stage VARCHAR",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS evolve_from VARCHAR",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS suffix VARCHAR",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS trainer_type VARCHAR",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS energy_type VARCHAR",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS card_effect VARCHAR",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS regulation_mark VARCHAR",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS attacks JSON",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS abilities JSON",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS weaknesses JSON",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS resistances JSON",
        # v52: National Pokédex mappings and exact Cardmarket products.
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS dex_ids JSONB",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS cardmarket_products JSONB",
        "ALTER TABLE cards ALTER COLUMN dex_ids TYPE JSONB USING dex_ids::jsonb",
        "ALTER TABLE cards ALTER COLUMN cardmarket_products TYPE JSONB USING cardmarket_products::jsonb",
        "UPDATE cards SET dex_ids = NULL WHERE dex_ids = 'null'::jsonb",
        "UPDATE cards SET cardmarket_products = NULL WHERE cardmarket_products = 'null'::jsonb",
        "CREATE INDEX IF NOT EXISTS idx_cards_dex_ids ON cards USING GIN (dex_ids)",
        # v59: Derived form-aware Pokédex entry mappings.
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS pokedex_entry_ids JSONB",
        "ALTER TABLE cards ALTER COLUMN pokedex_entry_ids TYPE JSONB USING pokedex_entry_ids::jsonb",
        "UPDATE cards SET pokedex_entry_ids = NULL WHERE pokedex_entry_ids = 'null'::jsonb",
        "CREATE INDEX IF NOT EXISTS idx_cards_pokedex_entry_ids ON cards USING GIN (pokedex_entry_ids)",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS retreat INTEGER",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS playable_fingerprint VARCHAR",
        "CREATE INDEX IF NOT EXISTS idx_cards_playable_fingerprint ON cards(playable_fingerprint)",
        "UPDATE binder_cards SET required_quantity = 1 WHERE required_quantity IS NULL",
        "UPDATE binder_cards SET required_quantity = 1 WHERE required_quantity < 1",
        "UPDATE binder_cards SET required_quantity = 99 WHERE required_quantity > 99",
        "ALTER TABLE binder_cards ALTER COLUMN required_quantity SET DEFAULT 1",
        "ALTER TABLE binder_cards ALTER COLUMN required_quantity SET NOT NULL",
        """DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'ck_binder_card_quantity_range'
            ) THEN
                ALTER TABLE binder_cards ADD CONSTRAINT ck_binder_card_quantity_range
                    CHECK (required_quantity >= 1 AND required_quantity <= 99);
            END IF;
        END$$""",
        "ALTER TABLE binder_cards DROP CONSTRAINT IF EXISTS uq_binder_card",
        """DO $$
        BEGIN
            -- One owned row may supply both exact-finish and legacy requirements.
            -- Build the replacement first; keep NULL requirements unique too.
            CREATE UNIQUE INDEX IF NOT EXISTS uq_binder_collection_item_finish
                ON binder_cards (binder_id, collection_item_id, COALESCE(required_variant, ''));
            ALTER TABLE binder_cards DROP CONSTRAINT IF EXISTS uq_binder_collection_item;
        END$$""",
        # v50: Product card ledger for dynamic product valuation and durable sold-card history.
        """CREATE TABLE IF NOT EXISTS product_cards (
            id SERIAL PRIMARY KEY,
            product_id INTEGER NOT NULL REFERENCES product_purchases(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id),
            card_id VARCHAR REFERENCES cards(id) ON DELETE SET NULL,
            collection_item_id INTEGER,
            initial_quantity INTEGER NOT NULL DEFAULT 1,
            active_quantity INTEGER NOT NULL DEFAULT 1,
            sold_quantity INTEGER NOT NULL DEFAULT 0,
            condition VARCHAR DEFAULT 'NM',
            variant VARCHAR NOT NULL DEFAULT 'Normal',
            lang VARCHAR DEFAULT 'en',
            purchase_price FLOAT,
            linked_at TIMESTAMP DEFAULT NOW(),
            CHECK (initial_quantity >= 1),
            CHECK (active_quantity >= 0),
            CHECK (sold_quantity >= 0),
            CHECK (active_quantity + sold_quantity <= initial_quantity)
        )""",
        """CREATE TABLE IF NOT EXISTS product_ledger_entries (
            id SERIAL PRIMARY KEY,
            product_card_id INTEGER REFERENCES product_cards(id) ON DELETE SET NULL,
            product_id INTEGER NOT NULL REFERENCES product_purchases(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id),
            entry_type VARCHAR NOT NULL DEFAULT 'card_sale',
            card_id VARCHAR REFERENCES cards(id) ON DELETE SET NULL,
            original_collection_item_id INTEGER,
            quantity INTEGER NOT NULL DEFAULT 1,
            amount FLOAT NOT NULL,
            event_date DATE NOT NULL,
            product_name VARCHAR,
            card_name VARCHAR,
            set_id VARCHAR,
            card_number VARCHAR,
            variant VARCHAR,
            condition VARCHAR,
            lang VARCHAR,
            notes TEXT,
            created_at TIMESTAMP DEFAULT NOW(),
            CHECK (quantity >= 1),
            CHECK (amount >= 0),
            CHECK (entry_type IN ('card_sale', 'flat_gain', 'adjustment', 'trade_out'))
        )""",
        "CREATE INDEX IF NOT EXISTS idx_product_cards_product_user ON product_cards(product_id, user_id)",
        "CREATE INDEX IF NOT EXISTS idx_product_cards_collection_item ON product_cards(collection_item_id)",
        "CREATE INDEX IF NOT EXISTS idx_product_ledger_product_user ON product_ledger_entries(product_id, user_id)",
        "ALTER TABLE product_cards DROP CONSTRAINT IF EXISTS product_cards_card_id_fkey",
        "ALTER TABLE product_cards ALTER COLUMN card_id DROP NOT NULL",
        "ALTER TABLE product_cards ADD CONSTRAINT product_cards_card_id_fkey FOREIGN KEY (card_id) REFERENCES cards(id) ON DELETE SET NULL",
        "ALTER TABLE product_ledger_entries DROP CONSTRAINT IF EXISTS product_ledger_entries_card_id_fkey",
        "ALTER TABLE product_ledger_entries ADD CONSTRAINT product_ledger_entries_card_id_fkey FOREIGN KEY (card_id) REFERENCES cards(id) ON DELETE SET NULL",
        "ALTER TABLE product_ledger_entries ADD COLUMN IF NOT EXISTS product_name VARCHAR",
        "ALTER TABLE product_ledger_entries ADD COLUMN IF NOT EXISTS card_name VARCHAR",
        "ALTER TABLE product_ledger_entries ADD COLUMN IF NOT EXISTS set_id VARCHAR",
        "ALTER TABLE product_ledger_entries ADD COLUMN IF NOT EXISTS card_number VARCHAR",
        "ALTER TABLE product_ledger_entries DROP CONSTRAINT IF EXISTS ck_product_ledger_entry_type",
        "ALTER TABLE product_ledger_entries DROP CONSTRAINT IF EXISTS product_ledger_entries_entry_type_check",
        "ALTER TABLE product_ledger_entries ADD CONSTRAINT ck_product_ledger_entry_type CHECK (entry_type IN ('card_sale', 'flat_gain', 'adjustment', 'trade_out'))",
        # v51: Trade logger with durable value snapshots.
        """CREATE TABLE IF NOT EXISTS trades (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            partner_name VARCHAR,
            trade_date DATE NOT NULL,
            notes TEXT,
            outgoing_value FLOAT NOT NULL DEFAULT 0,
            incoming_value FLOAT NOT NULL DEFAULT 0,
            value_delta FLOAT NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT NOW(),
            CHECK (outgoing_value >= 0),
            CHECK (incoming_value >= 0)
        )""",
        """CREATE TABLE IF NOT EXISTS trade_items (
            id SERIAL PRIMARY KEY,
            trade_id INTEGER NOT NULL REFERENCES trades(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id),
            direction VARCHAR NOT NULL,
            card_id VARCHAR REFERENCES cards(id) ON DELETE SET NULL,
            original_collection_item_id INTEGER,
            created_collection_item_id INTEGER,
            product_card_id INTEGER,
            quantity INTEGER NOT NULL DEFAULT 1,
            value_per_card FLOAT NOT NULL DEFAULT 0,
            value_total FLOAT NOT NULL DEFAULT 0,
            card_name VARCHAR,
            set_id VARCHAR,
            card_number VARCHAR,
            variant VARCHAR,
            condition VARCHAR,
            lang VARCHAR,
            notes TEXT,
            created_at TIMESTAMP DEFAULT NOW(),
            CHECK (direction IN ('outgoing', 'incoming')),
            CHECK (quantity >= 1),
            CHECK (value_per_card >= 0),
            CHECK (value_total >= 0)
        )""",
        "CREATE INDEX IF NOT EXISTS idx_trades_user_date ON trades(user_id, trade_date DESC, id DESC)",
        "CREATE INDEX IF NOT EXISTS idx_trade_items_trade ON trade_items(trade_id)",
        "CREATE INDEX IF NOT EXISTS idx_trade_items_user_card ON trade_items(user_id, card_id)",
        "ALTER TABLE trade_items DROP CONSTRAINT IF EXISTS trade_items_card_id_fkey",
        "ALTER TABLE trade_items ALTER COLUMN card_id DROP NOT NULL",
        "ALTER TABLE trade_items ADD CONSTRAINT trade_items_card_id_fkey FOREIGN KEY (card_id) REFERENCES cards(id) ON DELETE SET NULL",
        # v52: Exact inventory and product-ledger provenance for atomic trade edits.
        "ALTER TABLE trade_items ADD COLUMN IF NOT EXISTS purchase_price FLOAT",
        "ALTER TABLE trade_items ADD COLUMN IF NOT EXISTS snapshot_version INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE trade_items DROP CONSTRAINT IF EXISTS ck_trade_items_purchase_price_non_negative",
        "ALTER TABLE trade_items ADD CONSTRAINT ck_trade_items_purchase_price_non_negative CHECK (purchase_price IS NULL OR purchase_price >= 0)",
        "ALTER TABLE trade_items DROP CONSTRAINT IF EXISTS ck_trade_items_snapshot_version_non_negative",
        "ALTER TABLE trade_items ADD CONSTRAINT ck_trade_items_snapshot_version_non_negative CHECK (snapshot_version >= 0)",
        "ALTER TABLE product_ledger_entries ADD COLUMN IF NOT EXISTS trade_item_id INTEGER",
        "ALTER TABLE product_ledger_entries DROP CONSTRAINT IF EXISTS product_ledger_entries_trade_item_id_fkey",
        "ALTER TABLE product_ledger_entries ADD CONSTRAINT product_ledger_entries_trade_item_id_fkey FOREIGN KEY (trade_item_id) REFERENCES trade_items(id) ON DELETE SET NULL",
        "CREATE INDEX IF NOT EXISTS idx_product_ledger_trade_item ON product_ledger_entries(trade_item_id)",
        # v53: Versioned combined card and sealed-product portfolio snapshots.
        # Existing rows remain calculation_version=1 and retain their historical values.
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS calculation_version INTEGER NOT NULL DEFAULT 1",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS cards_value FLOAT",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS products_value FLOAT",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS cards_cost FLOAT",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS products_cost FLOAT",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS performance_cost_basis FLOAT",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS realized_value FLOAT",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS unrealized_pnl FLOAT",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS realized_pnl FLOAT",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS total_pnl FLOAT",
        "ALTER TABLE portfolio_snapshots ADD COLUMN IF NOT EXISTS product_value_fallback_count INTEGER",
        "CREATE INDEX IF NOT EXISTS ix_product_purchases_user_id ON product_purchases(user_id)",
        "CREATE INDEX IF NOT EXISTS ix_portfolio_snapshots_user_date ON portfolio_snapshots(user_id, date)",
        # v54: Explicit product lifecycle. Legacy products without enough
        # provenance are held for review instead of being assumed sealed.
        "ALTER TABLE product_purchases ADD COLUMN IF NOT EXISTS lifecycle_status VARCHAR",
        """UPDATE product_purchases
           SET lifecycle_status = CASE
               WHEN EXISTS (
                   SELECT 1 FROM product_cards
                   WHERE product_cards.product_id = product_purchases.id
               ) OR EXISTS (
                   SELECT 1 FROM product_ledger_entries
                   WHERE product_ledger_entries.product_id = product_purchases.id
               ) THEN 'opened'
               WHEN sold_price IS NOT NULL THEN 'sold'
               ELSE 'review'
           END
           WHERE lifecycle_status IS NULL""",
        "ALTER TABLE product_purchases ALTER COLUMN lifecycle_status SET DEFAULT 'sealed'",
        "ALTER TABLE product_purchases ALTER COLUMN lifecycle_status SET NOT NULL",
        "ALTER TABLE product_purchases DROP CONSTRAINT IF EXISTS ck_product_purchases_lifecycle_status",
        "ALTER TABLE product_purchases ADD CONSTRAINT ck_product_purchases_lifecycle_status CHECK (lifecycle_status IN ('sealed', 'opened', 'sold', 'review'))",
        # v55: Batch-created products remain independent while retaining their
        # shared creation group for convenient presentation.
        "ALTER TABLE product_purchases ADD COLUMN IF NOT EXISTS batch_id VARCHAR",
        "CREATE INDEX IF NOT EXISTS ix_product_purchases_user_batch ON product_purchases(user_id, batch_id)",
        # v56: Optional manual imagery and Cardmarket references for sealed products.
        "ALTER TABLE product_purchases ADD COLUMN IF NOT EXISTS image_url VARCHAR",
        "ALTER TABLE product_purchases ADD COLUMN IF NOT EXISTS cardmarket_url VARCHAR",
        """UPDATE sets
           SET is_digital = TRUE
           WHERE COALESCE(is_digital, FALSE) = FALSE
             AND (
               lower(COALESCE(series, '')) LIKE '%pocket%'
               OR COALESCE(images_logo, '') LIKE '%/tcgp/%'
               OR COALESCE(images_symbol, '') LIKE '%/tcgp/%'
             )""",
        """UPDATE cards
           SET is_digital = TRUE
           WHERE COALESCE(is_digital, FALSE) = FALSE
             AND EXISTS (
               SELECT 1 FROM sets
               WHERE sets.is_digital = TRUE
                 AND sets.tcg_set_id = cards.set_id
                 AND sets.lang = cards.lang
             )""",
        # Public binders feature: user profile sharing settings
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS public_handle VARCHAR",
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_public_handle ON users (public_handle)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_profile_public BOOLEAN DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS public_show_values BOOLEAN DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS wishlist_visibility VARCHAR DEFAULT 'private'",
        "ALTER TABLE binders ADD COLUMN IF NOT EXISTS is_public BOOLEAN DEFAULT FALSE",
        # Enforce NOT NULL on new boolean columns for upgraded installs (ADD COLUMN with DEFAULT backfills existing rows first)
        "ALTER TABLE users ALTER COLUMN is_profile_public SET NOT NULL",
        "ALTER TABLE users ALTER COLUMN public_show_values SET NOT NULL",
        "UPDATE users SET wishlist_visibility = 'private' WHERE wishlist_visibility IS NULL OR wishlist_visibility NOT IN ('private', 'trade_matches', 'public')",
        "ALTER TABLE users ALTER COLUMN wishlist_visibility SET DEFAULT 'private'",
        "ALTER TABLE users ALTER COLUMN wishlist_visibility SET NOT NULL",
        """DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'ck_users_wishlist_visibility'
                  AND conrelid = 'users'::regclass
            ) THEN
                ALTER TABLE users
                    ADD CONSTRAINT ck_users_wishlist_visibility
                    CHECK (wishlist_visibility IN ('private', 'trade_matches', 'public'));
            END IF;
        END$$""",
        "ALTER TABLE binders ALTER COLUMN is_public SET NOT NULL",
        # v57: Track metadata enrichment attempts independently from general card updates.
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS last_metadata_enrichment_attempt_at TIMESTAMP",
        "CREATE INDEX IF NOT EXISTS ix_cards_last_metadata_enrichment_attempt_at ON cards(last_metadata_enrichment_attempt_at)",
        # v58: Persistent, filesystem-backed scanner queue with fair dispatch,
        # expiring processing leases, and cross-worker Gemini pacing.
        """CREATE TABLE IF NOT EXISTS scan_jobs (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            status VARCHAR NOT NULL DEFAULT 'pending',
            created_at TIMESTAMP NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
            started_at TIMESTAMP,
            finished_at TIMESTAMP,
            expires_at TIMESTAMP NOT NULL,
            error_message TEXT,
            CONSTRAINT ck_scan_jobs_status
                CHECK (status IN ('pending', 'running', 'done', 'failed'))
        )""",
        """CREATE TABLE IF NOT EXISTS scan_job_items (
            id SERIAL PRIMARY KEY,
            job_id INTEGER NOT NULL REFERENCES scan_jobs(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            image_path VARCHAR,
            content_type VARCHAR NOT NULL DEFAULT 'image/jpeg',
            byte_size INTEGER NOT NULL,
            batch_mode BOOLEAN NOT NULL DEFAULT FALSE,
            status VARCHAR NOT NULL DEFAULT 'pending',
            resolved BOOLEAN NOT NULL DEFAULT FALSE,
            attempts INTEGER NOT NULL DEFAULT 0,
            transient_failures INTEGER NOT NULL DEFAULT 0,
            next_attempt_at TIMESTAMP,
            retry_reason VARCHAR,
            lease_token VARCHAR,
            lease_expires_at TIMESTAMP,
            recognized JSON,
            matches JSON,
            error TEXT,
            created_at TIMESTAMP NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_scan_job_item_position UNIQUE (job_id, position),
            CONSTRAINT ck_scan_job_items_status
                CHECK (status IN ('pending', 'processing', 'retrying', 'done', 'failed')),
            CONSTRAINT ck_scan_job_items_attempts_non_negative CHECK (attempts >= 0),
            CONSTRAINT ck_scan_job_items_transient_failures_non_negative
                CHECK (transient_failures >= 0)
        )""",
        """CREATE TABLE IF NOT EXISTS scan_queue_user_state (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            last_dispatched_at TIMESTAMP
        )""",
        """CREATE TABLE IF NOT EXISTS gemini_quota_state (
            key_fingerprint VARCHAR PRIMARY KEY,
            tokens DOUBLE PRECISION,
            last_refill_at TIMESTAMP,
            next_request_at TIMESTAMP,
            blocked_until TIMESTAMP,
            blocked_reason VARCHAR,
            consecutive_daily_failures INTEGER NOT NULL DEFAULT 0,
            interactive_pending_until TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT NOW()
        )""",
        "ALTER TABLE gemini_quota_state ADD COLUMN IF NOT EXISTS tokens DOUBLE PRECISION",
        "ALTER TABLE gemini_quota_state ADD COLUMN IF NOT EXISTS last_refill_at TIMESTAMP",
        "ALTER TABLE gemini_quota_state ADD COLUMN IF NOT EXISTS blocked_reason VARCHAR",
        "ALTER TABLE gemini_quota_state ADD COLUMN IF NOT EXISTS consecutive_daily_failures INTEGER NOT NULL DEFAULT 0",
        """CREATE TABLE IF NOT EXISTS scanner_provider_limit_state (
            scope_fingerprint VARCHAR PRIMARY KEY,
            provider VARCHAR NOT NULL,
            blocked_until TIMESTAMP,
            blocked_reason VARCHAR,
            updated_at TIMESTAMP NOT NULL DEFAULT NOW()
        )""",
        "ALTER TABLE scan_job_items ADD COLUMN IF NOT EXISTS batch_mode BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE scan_job_items ADD COLUMN IF NOT EXISTS retry_reason VARCHAR",
        "CREATE INDEX IF NOT EXISTS ix_scan_jobs_user_id ON scan_jobs(user_id)",
        "CREATE INDEX IF NOT EXISTS ix_scan_jobs_status ON scan_jobs(status)",
        "CREATE INDEX IF NOT EXISTS ix_scan_jobs_expires_at ON scan_jobs(expires_at)",
        "CREATE INDEX IF NOT EXISTS ix_scan_jobs_user_status_created ON scan_jobs(user_id, status, created_at)",
        "CREATE INDEX IF NOT EXISTS ix_scan_job_items_job_id ON scan_job_items(job_id)",
        "CREATE INDEX IF NOT EXISTS ix_scan_job_items_user_id ON scan_job_items(user_id)",
        "CREATE INDEX IF NOT EXISTS ix_scan_job_items_status ON scan_job_items(status)",
        "CREATE INDEX IF NOT EXISTS ix_scan_job_items_resolved ON scan_job_items(resolved)",
        "CREATE INDEX IF NOT EXISTS ix_scan_job_items_next_attempt_at ON scan_job_items(next_attempt_at)",
        "CREATE INDEX IF NOT EXISTS ix_scan_job_items_lease_token ON scan_job_items(lease_token)",
        "CREATE INDEX IF NOT EXISTS ix_scan_job_items_lease_expires_at ON scan_job_items(lease_expires_at)",
        """CREATE INDEX IF NOT EXISTS ix_scan_job_items_dispatch
           ON scan_job_items(status, next_attempt_at, lease_expires_at, user_id)""",
        "CREATE INDEX IF NOT EXISTS ix_scan_queue_user_state_last_dispatched_at ON scan_queue_user_state(last_dispatched_at)",
        "CREATE INDEX IF NOT EXISTS ix_gemini_quota_state_next_request_at ON gemini_quota_state(next_request_at)",
        "CREATE INDEX IF NOT EXISTS ix_scanner_provider_limit_state_blocked_until ON scanner_provider_limit_state(blocked_until)",
        # Optional physical card list destination for a batch scan job.
        "ALTER TABLE scan_jobs ADD COLUMN IF NOT EXISTS binder_id INTEGER REFERENCES binders(id) ON DELETE SET NULL",
        "CREATE INDEX IF NOT EXISTS ix_scan_jobs_binder_id ON scan_jobs(binder_id)",
        # v59: User-owned manual cards and copy-only shared templates.
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS custom_owner_id INTEGER",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS is_shared_template BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE cards ADD COLUMN IF NOT EXISTS custom_source_card_id VARCHAR",
        "CREATE INDEX IF NOT EXISTS ix_cards_custom_owner_id ON cards(custom_owner_id)",
        "CREATE INDEX IF NOT EXISTS ix_cards_custom_source_card_id ON cards(custom_source_card_id)",
        """DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'cards_custom_owner_id_fkey'
            ) THEN
                ALTER TABLE cards
                    ADD CONSTRAINT cards_custom_owner_id_fkey
                    FOREIGN KEY (custom_owner_id) REFERENCES users(id) ON DELETE CASCADE;
            END IF;
        END$$""",
        # v60-v62: Decks share the binder/card-list model instead of creating a
        # parallel ownership and allocation system.
        "ALTER TABLE binders ADD COLUMN IF NOT EXISTS target_size INTEGER",
        "ALTER TABLE binders ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT NOW()",
        # Preserve Decks created by preview installations of the original PR
        # before Decks moved into the shared Card List tables. The source id is
        # retained only as an idempotency key; migrated Decks are always plans.
        "ALTER TABLE binders ADD COLUMN IF NOT EXISTS legacy_deck_id INTEGER",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_binders_legacy_deck_id ON binders(legacy_deck_id)",
        """CREATE TABLE IF NOT EXISTS card_list_legacy_deck_migrations (
            legacy_deck_id INTEGER PRIMARY KEY,
            binder_id INTEGER NOT NULL,
            migrated_at TIMESTAMP NOT NULL DEFAULT NOW()
        )""",
        # Existing binders retain their type. Format used to be optional
        # metadata, so it is not reliable evidence that a Planned Binder was
        # intended to become a Deck.
        "CREATE INDEX IF NOT EXISTS ix_binder_cards_collection_item_id ON binder_cards(collection_item_id)",
        """CREATE INDEX IF NOT EXISTS ix_binder_cards_plan_lookup
           ON binder_cards(binder_id, card_id)
           WHERE collection_item_id IS NULL""",
        """DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'ck_binders_target_size'
            ) THEN
                ALTER TABLE binders
                    ADD CONSTRAINT ck_binders_target_size
                    CHECK (target_size IS NULL OR target_size IN (20, 40, 60));
            END IF;
        END$$""",
        """DO $$
        BEGIN
            IF to_regclass('public.decks') IS NOT NULL
               AND to_regclass('public.deck_entries') IS NOT NULL THEN
                ALTER TABLE decks ADD COLUMN IF NOT EXISTS format VARCHAR NOT NULL DEFAULT 'Casual';

                INSERT INTO binders (
                    name, user_id, description, color, binder_type, format,
                    target_size, is_public, created_at, updated_at, legacy_deck_id
                )
                SELECT
                    d.name, d.user_id, d.description, '#EE1515', 'deck',
                    COALESCE(NULLIF(d.format, ''), 'Casual'), d.target_size,
                    FALSE, d.created_at, d.updated_at, d.id
                FROM decks d
                WHERE NOT EXISTS (
                    SELECT 1 FROM card_list_legacy_deck_migrations m
                    WHERE m.legacy_deck_id = d.id
                )
                  AND NOT EXISTS (
                    SELECT 1 FROM binders b WHERE b.legacy_deck_id = d.id
                );

                INSERT INTO binder_cards (
                    binder_id, card_id, required_quantity, added_at
                )
                SELECT
                    b.id, de.card_id,
                    LEAST(GREATEST(de.required_quantity, 1), 99),
                    de.created_at
                FROM deck_entries de
                JOIN binders b ON b.legacy_deck_id = de.deck_id
                WHERE NOT EXISTS (
                    SELECT 1 FROM card_list_legacy_deck_migrations m
                    WHERE m.legacy_deck_id = de.deck_id
                )
                  AND NOT EXISTS (
                    SELECT 1
                    FROM binder_cards bc
                    WHERE bc.binder_id = b.id
                      AND bc.card_id = de.card_id
                      AND bc.collection_item_id IS NULL
                );

                INSERT INTO card_list_legacy_deck_migrations (legacy_deck_id, binder_id)
                SELECT d.id, b.id
                FROM decks d
                JOIN binders b ON b.legacy_deck_id = d.id
                WHERE NOT EXISTS (
                    SELECT 1 FROM card_list_legacy_deck_migrations m
                    WHERE m.legacy_deck_id = d.id
                );
            END IF;
        END$$""",
        # PWA P1: replayable results for Idempotency-Key requests.
        """CREATE TABLE IF NOT EXISTS idempotency_keys (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            key VARCHAR(64) NOT NULL,
            scope VARCHAR(64) NOT NULL,
            request_hash VARCHAR(64) NOT NULL,
            response_status INTEGER NOT NULL,
            response_body JSONB NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT NOW(),
            expires_at TIMESTAMP NOT NULL,
            CONSTRAINT uq_idempotency_user_key UNIQUE (user_id, key)
        )""",
        "CREATE INDEX IF NOT EXISTS ix_idempotency_keys_expires_at ON idempotency_keys(expires_at)",
        # PWA P10: Web Push subscriptions for price alerts.
        """CREATE TABLE IF NOT EXISTS push_subscriptions (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            endpoint TEXT NOT NULL,
            p256dh VARCHAR(255) NOT NULL,
            auth VARCHAR(255) NOT NULL,
            user_agent VARCHAR(255),
            created_at TIMESTAMP NOT NULL DEFAULT NOW(),
            last_seen_at TIMESTAMP NOT NULL DEFAULT NOW(),
            last_success_at TIMESTAMP,
            failure_count INTEGER NOT NULL DEFAULT 0,
            CONSTRAINT uq_push_subscription_endpoint UNIQUE (endpoint)
        )""",
        "CREATE INDEX IF NOT EXISTS ix_push_subscriptions_user_id ON push_subscriptions(user_id)",
        # Set-level artwork sweep bookkeeping. Card art TCGdex publishes after a
        # card was synced is picked up by services/artwork_backfill.py, which
        # records when each set was last checked and how many consecutive checks
        # found nothing (backoff).
        "ALTER TABLE sets ADD COLUMN IF NOT EXISTS artwork_checked_at TIMESTAMP",
        "ALTER TABLE sets ADD COLUMN IF NOT EXISTS artwork_check_attempts INTEGER DEFAULT 0",
        # Per-user manual image fallbacks for catalogue cards without official
        # artwork. The shared cards.custom_image_url stays admin-managed, so this
        # table is the only place a trainer's own fallback is stored.
        """CREATE TABLE IF NOT EXISTS card_image_overrides (
            id VARCHAR(36) PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            card_id VARCHAR NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
            url VARCHAR NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_card_image_override_user_card UNIQUE (user_id, card_id)
        )""",
        "CREATE INDEX IF NOT EXISTS ix_card_image_overrides_card_id ON card_image_overrides(card_id)",
        "CREATE INDEX IF NOT EXISTS ix_card_image_overrides_user_id ON card_image_overrides(user_id)",
    ]
    for stmt in migrations:
        try:
            conn.execute(text(stmt))
            conn.commit()
        except Exception:
            conn.rollback()


def harden_collection_variant_constraints(target_engine=None):
    """Reject unsupported stored variants and enforce the canonical contract.

    Anything outside the four physical variants is ambiguous and must be
    corrected deliberately instead of being silently coerced to a potentially
    wrong price category. PostgreSQL receives CHECK/NOT NULL constraints;
    existing SQLite databases receive equivalent insert/update triggers because
    SQLite cannot add those constraints to an existing table in place.
    """
    target_engine = target_engine or engine
    allowed_sql = "('Normal', 'Holo', 'Reverse Holo', 'First Edition')"
    with target_engine.begin() as conn:
        invalid = conn.execute(text(f"""
            SELECT source_table, row_id, variant
            FROM (
                SELECT 'collection' AS source_table, id AS row_id, variant, 0 AS nullable FROM collection
                UNION ALL
                SELECT 'product_cards', id, variant, 0 FROM product_cards
                UNION ALL
                SELECT 'product_ledger_entries', id, variant, 1 FROM product_ledger_entries
                UNION ALL
                SELECT 'trade_items', id, variant, 1 FROM trade_items
            ) stored_variants
            WHERE (variant IS NULL AND nullable = 0)
               OR (variant IS NOT NULL AND variant NOT IN {allowed_sql})
            ORDER BY source_table, row_id
            LIMIT 20
        """)).fetchall()
        if invalid:
            sample = ", ".join(
                f"{row.source_table}#{row.row_id}={row.variant!r}" for row in invalid
            )
            raise RuntimeError(
                "Unsupported stored collection variants must be corrected before startup: " + sample
            )

        if target_engine.dialect.name == "sqlite":
            constraints = (
                ("collection", False),
                ("product_cards", False),
                ("product_ledger_entries", True),
                ("trade_items", True),
            )
            for table_name, nullable in constraints:
                invalid_when = f"NEW.variant NOT IN {allowed_sql}"
                if nullable:
                    invalid_when = f"NEW.variant IS NOT NULL AND {invalid_when}"
                else:
                    invalid_when = f"NEW.variant IS NULL OR {invalid_when}"
                for action in ("INSERT", "UPDATE OF variant"):
                    suffix = "insert" if action == "INSERT" else "update"
                    conn.execute(text(f"""
                        CREATE TRIGGER IF NOT EXISTS ck_{table_name}_variant_{suffix}
                        BEFORE {action} ON {table_name}
                        WHEN {invalid_when}
                        BEGIN
                            SELECT RAISE(ABORT, 'unsupported collection variant');
                        END
                    """))
            return

        if target_engine.dialect.name != "postgresql":
            raise RuntimeError(
                f"Variant constraint hardening is not implemented for {target_engine.dialect.name}"
            )

        # Existing installations may predate the ORM-level nullability contract.
        # Apply it only after the audit above proves that no row would be
        # reclassified or discarded by doing so.
        conn.execute(text("ALTER TABLE collection ALTER COLUMN variant SET DEFAULT 'Normal'"))
        conn.execute(text("ALTER TABLE collection ALTER COLUMN variant SET NOT NULL"))
        conn.execute(text("ALTER TABLE product_cards ALTER COLUMN variant SET DEFAULT 'Normal'"))
        conn.execute(text("ALTER TABLE product_cards ALTER COLUMN variant SET NOT NULL"))

        constraints = (
            ("collection", "ck_collection_variant", False),
            ("product_cards", "ck_product_cards_variant", False),
            ("product_ledger_entries", "ck_product_ledger_variant", True),
            ("trade_items", "ck_trade_items_variant", True),
        )
        for table_name, constraint_name, nullable in constraints:
            expression = f"variant IN {allowed_sql}"
            if nullable:
                expression = f"variant IS NULL OR {expression}"
            conn.execute(text(f"""
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conname = '{constraint_name}'
                          AND conrelid = '{table_name}'::regclass
                    ) THEN
                        ALTER TABLE {table_name}
                            ADD CONSTRAINT {constraint_name} CHECK ({expression});
                    END IF;
                END$$
            """))


OIDC_IDENTITY_TABLE = "oidc_identities"


def migrate_oidc_auth_schema(target_engine=None):
    """Apply and verify the authentication schema required for OIDC identities.

    This is a security-critical boundary, not a best-effort cleanup: OIDC-only
    deployments must never start against a database that silently lacks the
    identity uniqueness/FK rules or still requires a local password hash. The
    caller invokes this outside the legacy error-swallowing migration loop so a
    failure aborts startup rather than leaving an unconstrained schema serving
    traffic.

    The function is idempotent: it is safe on a fresh database (``create_all``
    has already created the table) and on an upgraded database, where it drops
    the legacy NOT NULL on ``users.hashed_password`` and creates/repairs the
    identity table constraints.
    """
    target_engine = target_engine or engine
    dialect = target_engine.dialect.name

    with target_engine.begin() as conn:
        if dialect == "postgresql":
            conn.execute(
                text("ALTER TABLE users ALTER COLUMN hashed_password DROP NOT NULL")
            )
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS {OIDC_IDENTITY_TABLE} (
                    id SERIAL PRIMARY KEY,
                    issuer VARCHAR(1024) NOT NULL,
                    subject VARCHAR(255) NOT NULL,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                    CONSTRAINT uq_oidc_identity_issuer_subject
                        UNIQUE (issuer, subject),
                    CONSTRAINT uq_oidc_identity_issuer_user
                        UNIQUE (issuer, user_id)
                )
            """))
            # Repair a partially-created table from an interrupted earlier run.
            for constraint_name, columns in (
                ("uq_oidc_identity_issuer_subject", "issuer, subject"),
                ("uq_oidc_identity_issuer_user", "issuer, user_id"),
            ):
                conn.execute(text(f"""
                    DO $$
                    BEGIN
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_constraint
                            WHERE conname = '{constraint_name}'
                              AND conrelid = '{OIDC_IDENTITY_TABLE}'::regclass
                        ) THEN
                            ALTER TABLE {OIDC_IDENTITY_TABLE}
                                ADD CONSTRAINT {constraint_name} UNIQUE ({columns});
                        END IF;
                    END$$
                """))
            conn.execute(text(f"""
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conname = '{OIDC_IDENTITY_TABLE}_user_id_fkey'
                          AND conrelid = '{OIDC_IDENTITY_TABLE}'::regclass
                    ) THEN
                        ALTER TABLE {OIDC_IDENTITY_TABLE}
                            ADD CONSTRAINT {OIDC_IDENTITY_TABLE}_user_id_fkey
                            FOREIGN KEY (user_id) REFERENCES users(id)
                            ON DELETE CASCADE;
                    END IF;
                END$$
            """))
            _verify_oidc_auth_schema_postgres(conn)
            return

        if dialect == "sqlite":
            columns = {
                row[1]: row for row in conn.execute(text("PRAGMA table_info(users)"))
            }
            hashed_password = columns.get("hashed_password")
            if hashed_password is None or hashed_password[3]:
                raise RuntimeError(
                    "Existing SQLite users.hashed_password is NOT NULL; this build "
                    "requires nullable password hashes for SSO accounts. Upgrade "
                    "with a PostgreSQL database or recreate the SQLite database."
                )
            exists = conn.execute(text(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = :name"
            ), {"name": OIDC_IDENTITY_TABLE}).scalar()
            if not exists:
                raise RuntimeError(
                    f"SQLite schema is missing the {OIDC_IDENTITY_TABLE} table"
                )
            return

        raise RuntimeError(
            f"OIDC auth schema migration is not implemented for {dialect}"
        )


def _verify_oidc_auth_schema_postgres(conn):
    """Fail fast unless the PostgreSQL auth schema has the required shape."""
    nullable = conn.execute(text("""
        SELECT is_nullable
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = 'users'
          AND column_name = 'hashed_password'
    """)).scalar()
    if nullable != "YES":
        raise RuntimeError(
            "users.hashed_password must be nullable for SSO-only accounts"
        )

    table_exists = conn.execute(text(
        "SELECT to_regclass(:name)"
    ), {"name": OIDC_IDENTITY_TABLE}).scalar()
    if not table_exists:
        raise RuntimeError(f"Missing required table {OIDC_IDENTITY_TABLE}")

    constraints = {
        row[0]
        for row in conn.execute(text(f"""
            SELECT conname FROM pg_constraint
            WHERE conrelid = '{OIDC_IDENTITY_TABLE}'::regclass
              AND contype = 'u'
        """))
    }
    missing = {
        "uq_oidc_identity_issuer_subject",
        "uq_oidc_identity_issuer_user",
    } - constraints
    if missing:
        raise RuntimeError(
            "OIDC identity uniqueness constraints are missing: " + ", ".join(sorted(missing))
        )

    cascade = conn.execute(text(f"""
        SELECT confdeltype FROM pg_constraint
        WHERE conrelid = '{OIDC_IDENTITY_TABLE}'::regclass
          AND contype = 'f'
          AND confrelid = 'users'::regclass
    """)).scalar()
    if cascade != "c":
        raise RuntimeError(
            "OIDC identity user foreign key must use ON DELETE CASCADE"
        )


OIDC_TRANSACTION_TABLE = "oidc_auth_transactions"

_OIDC_TRANSACTION_COLUMNS = {
    "id",
    "operation",
    "phase",
    "issuer",
    "state_digest",
    "browser_digest",
    "nonce_ciphertext",
    "verifier_ciphertext",
    "subject",
    "auth_time",
    "username_hint",
    "user_id",
    "bearer_fingerprint",
    "handoff_digest",
    "expires_at",
    "created_at",
    "consumed_at",
}

_OIDC_TRANSACTION_CHECKS = {
    "ck_oidc_transaction_operation": "operation IN ('login', 'link')",
    "ck_oidc_transaction_phase": "phase IN ('authorization', 'handoff')",
}


def migrate_oidc_transaction_schema(target_engine=None):
    """Apply and verify the DB-backed OIDC transaction schema.

    Like the identity migration this is a fail-fast security boundary: without
    the transaction table, unique one-use digests and the user cascade, OIDC
    endpoints must not serve traffic. It runs outside the legacy
    error-swallowing migration loop and is idempotent on fresh and upgraded
    databases.

    PostgreSQL also drops the ``created_at`` default: every insert supplies the
    value, so a default would only mask a caller that forgot. SQLite keeps its
    default because dropping it needs a full table rebuild; inserts still pass
    the value explicitly there.
    """
    target_engine = target_engine or engine
    dialect = target_engine.dialect.name

    with target_engine.begin() as conn:
        if dialect == "postgresql":
            conn.execute(text(f"""
                CREATE TABLE IF NOT EXISTS {OIDC_TRANSACTION_TABLE} (
                    id SERIAL PRIMARY KEY,
                    operation VARCHAR(16) NOT NULL,
                    phase VARCHAR(16) NOT NULL,
                    issuer VARCHAR(1024) NOT NULL,
                    state_digest VARCHAR(64),
                    browser_digest VARCHAR(64) NOT NULL,
                    nonce_ciphertext BYTEA,
                    verifier_ciphertext BYTEA,
                    subject VARCHAR(255),
                    auth_time INTEGER,
                    username_hint VARCHAR(64),
                    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                    bearer_fingerprint VARCHAR(64),
                    handoff_digest VARCHAR(64),
                    expires_at TIMESTAMP NOT NULL,
                    created_at TIMESTAMP NOT NULL,
                    consumed_at TIMESTAMP,
                    CONSTRAINT uq_oidc_transaction_state_digest
                        UNIQUE (state_digest),
                    CONSTRAINT uq_oidc_transaction_handoff_digest
                        UNIQUE (handoff_digest),
                    CONSTRAINT ck_oidc_transaction_operation
                        CHECK (operation IN ('login', 'link')),
                    CONSTRAINT ck_oidc_transaction_phase
                        CHECK (phase IN ('authorization', 'handoff'))
                )
            """))
            # Upgrade an existing transaction table from before the bounded
            # username-hint column. Fail-fast verification below still runs.
            conn.execute(text(
                f"ALTER TABLE {OIDC_TRANSACTION_TABLE} "
                "ADD COLUMN IF NOT EXISTS username_hint VARCHAR(64)"
            ))
            # Every insert supplies created_at; a database default would only
            # hide a caller that forgot. Metadata-only and idempotent on an
            # upgraded table. SQLite keeps its default: dropping it there needs a
            # full table rebuild, and inserts always pass the value anyway.
            conn.execute(text(
                f"ALTER TABLE {OIDC_TRANSACTION_TABLE} "
                "ALTER COLUMN created_at DROP DEFAULT"
            ))
            # Repair constraints from an interrupted earlier run.
            for constraint_name, columns in (
                ("uq_oidc_transaction_state_digest", "state_digest"),
                ("uq_oidc_transaction_handoff_digest", "handoff_digest"),
            ):
                conn.execute(text(f"""
                    DO $$
                    BEGIN
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_constraint
                            WHERE conname = '{constraint_name}'
                              AND conrelid = '{OIDC_TRANSACTION_TABLE}'::regclass
                        ) THEN
                            ALTER TABLE {OIDC_TRANSACTION_TABLE}
                                ADD CONSTRAINT {constraint_name} UNIQUE ({columns});
                        END IF;
                    END$$
                """))
            for constraint_name, expression in _OIDC_TRANSACTION_CHECKS.items():
                conn.execute(text(f"""
                    DO $$
                    BEGIN
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_constraint
                            WHERE conname = '{constraint_name}'
                              AND conrelid = '{OIDC_TRANSACTION_TABLE}'::regclass
                        ) THEN
                            ALTER TABLE {OIDC_TRANSACTION_TABLE}
                                ADD CONSTRAINT {constraint_name} CHECK ({expression});
                        END IF;
                    END$$
                """))
            conn.execute(text(f"""
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conrelid = '{OIDC_TRANSACTION_TABLE}'::regclass
                          AND contype = 'f'
                          AND confrelid = 'users'::regclass
                          AND confdeltype = 'c'
                    ) THEN
                        ALTER TABLE {OIDC_TRANSACTION_TABLE}
                            ADD CONSTRAINT {OIDC_TRANSACTION_TABLE}_user_id_fkey
                            FOREIGN KEY (user_id) REFERENCES users(id)
                            ON DELETE CASCADE;
                    END IF;
                END$$
            """))
            conn.execute(text(
                f"CREATE INDEX IF NOT EXISTS ix_oidc_transaction_browser_digest "
                f"ON {OIDC_TRANSACTION_TABLE} (browser_digest)"
            ))
            conn.execute(text(
                f"CREATE INDEX IF NOT EXISTS ix_oidc_transaction_expires_at "
                f"ON {OIDC_TRANSACTION_TABLE} (expires_at)"
            ))
            conn.execute(text(
                f"CREATE INDEX IF NOT EXISTS ix_oidc_transaction_user_id "
                f"ON {OIDC_TRANSACTION_TABLE} (user_id)"
            ))
            _verify_oidc_transaction_schema_postgres(conn)
            return

        if dialect == "sqlite":
            exists = conn.execute(text(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = :name"
            ), {"name": OIDC_TRANSACTION_TABLE}).scalar()
            if not exists:
                raise RuntimeError(
                    f"SQLite schema is missing the {OIDC_TRANSACTION_TABLE} table"
                )
            columns = {
                row[1]
                for row in conn.execute(
                    text(f"PRAGMA table_info({OIDC_TRANSACTION_TABLE})")
                )
            }
            if "username_hint" not in columns:
                conn.execute(text(
                    f"ALTER TABLE {OIDC_TRANSACTION_TABLE} "
                    "ADD COLUMN username_hint VARCHAR(64)"
                ))
                columns.add("username_hint")
            missing = _OIDC_TRANSACTION_COLUMNS - columns
            if missing:
                raise RuntimeError(
                    "OIDC transaction schema is missing columns: "
                    + ", ".join(sorted(missing))
                )
            unique_columns = set()
            for index_row in conn.execute(
                text(f"PRAGMA index_list({OIDC_TRANSACTION_TABLE})")
            ):
                if not index_row[2]:
                    continue
                index_name = index_row[1]
                unique_columns.add(frozenset(
                    row[2]
                    for row in conn.execute(
                        text(f"PRAGMA index_info('{index_name}')")
                    )
                    if row[2] is not None
                ))
            for required in ("state_digest", "handoff_digest"):
                if frozenset({required}) not in unique_columns:
                    raise RuntimeError(
                        f"OIDC transaction schema is missing UNIQUE({required})"
                    )
            table_sql = conn.execute(text(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = :name"
            ), {"name": OIDC_TRANSACTION_TABLE}).scalar() or ""
            for constraint_name in _OIDC_TRANSACTION_CHECKS:
                if constraint_name not in table_sql:
                    raise RuntimeError(
                        "OIDC transaction schema is missing CHECK constraint "
                        f"{constraint_name}"
                    )
            return

        raise RuntimeError(
            f"OIDC transaction schema migration is not implemented for {dialect}"
        )


def _verify_oidc_transaction_schema_postgres(conn):
    """Fail fast unless the PostgreSQL OIDC transaction schema is complete."""
    table_exists = conn.execute(text(
        "SELECT to_regclass(:name)"
    ), {"name": OIDC_TRANSACTION_TABLE}).scalar()
    if not table_exists:
        raise RuntimeError(f"Missing required table {OIDC_TRANSACTION_TABLE}")

    columns = {
        row[0]
        for row in conn.execute(text("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = :name
        """), {"name": OIDC_TRANSACTION_TABLE})
    }
    missing = _OIDC_TRANSACTION_COLUMNS - columns
    if missing:
        raise RuntimeError(
            "OIDC transaction schema is missing columns: "
            + ", ".join(sorted(missing))
        )

    constraints = {
        row[0]
        for row in conn.execute(text(f"""
            SELECT conname FROM pg_constraint
            WHERE conrelid = '{OIDC_TRANSACTION_TABLE}'::regclass
              AND contype IN ('u', 'c')
        """))
    }
    required_constraints = {
        "uq_oidc_transaction_state_digest",
        "uq_oidc_transaction_handoff_digest",
        *_OIDC_TRANSACTION_CHECKS,
    }
    missing_constraints = required_constraints - constraints
    if missing_constraints:
        raise RuntimeError(
            "OIDC transaction schema is missing constraints: "
            + ", ".join(sorted(missing_constraints))
        )

    cascade = conn.execute(text(f"""
        SELECT confdeltype FROM pg_constraint
        WHERE conrelid = '{OIDC_TRANSACTION_TABLE}'::regclass
          AND contype = 'f'
          AND confrelid = 'users'::regclass
    """)).scalar()
    if cascade != "c":
        raise RuntimeError(
            "OIDC transaction user foreign key must use ON DELETE CASCADE"
        )


def migrate_legacy_collection_binder_entries():
    """Link legacy card-level collection binder rows to an owned exact item."""
    from models import Binder, BinderCard, CollectionItem
    from services.binder_allocations import collection_binder_allocation_counts, stored_binder_quantity

    db = SessionLocal()
    try:
        entries = db.query(BinderCard, Binder.user_id).join(
            Binder, Binder.id == BinderCard.binder_id
        ).filter(
            (Binder.binder_type == "collection") | Binder.binder_type.is_(None),
            BinderCard.collection_item_id.is_(None),
        ).order_by(BinderCard.id.asc()).all()
        if not entries:
            return

        migrated = 0
        for entry, user_id in entries:
            requested = min(stored_binder_quantity(entry.required_quantity), 99)
            candidates = db.query(CollectionItem).filter(
                CollectionItem.user_id == user_id,
                CollectionItem.card_id == entry.card_id,
                CollectionItem.quantity > 0,
            ).order_by(CollectionItem.id.asc()).all()
            usage = collection_binder_allocation_counts(db, user_id, [item.id for item in candidates])
            target = next(
                (
                    item for item in candidates
                    if int(item.quantity or 0) - int(usage.get(item.id, 0) or 0) >= requested
                ),
                None,
            )
            if not target:
                continue
            entry.collection_item_id = target.id
            entry.required_quantity = requested
            migrated += 1

        db.commit()
        if migrated:
            logger.info("migrate_legacy_collection_binder_entries: migrated %s row(s)", migrated)
    except Exception as e:
        db.rollback()
        logger.warning("migrate_legacy_collection_binder_entries: migration aborted: %s", e)
    finally:
        db.close()


def migrate_custom_card_ownership():
    """Give legacy manual cards an owner and isolate every user's references.

    The first-created admin keeps the original as a shared template. Every
    other user who references that card receives one independent private clone,
    and all of that user's live and historical references move to the clone.
    """
    from uuid import uuid4

    from models import (
        Binder,
        BinderCard,
        Card,
        CollectionItem,
        CustomCardMatch,
        PriceHistory,
        ProductCard,
        ProductLedgerEntry,
        TradeItem,
        User,
        WishlistItem,
    )

    db = SessionLocal()
    try:
        first_admin = db.query(User).filter(
            User.role == "admin"
        ).order_by(User.created_at.asc().nulls_last(), User.id.asc()).first()
        legacy_cards = db.query(Card).filter(
            Card.is_custom == True,
            Card.custom_owner_id.is_(None),
        ).order_by(Card.id.asc()).with_for_update(of=Card).all()
        if not legacy_cards:
            return
        if not first_admin:
            logger.warning(
                "migrate_custom_card_ownership: deferred because no admin account exists"
            )
            return

        migrated_cards = 0
        created_clones = 0
        for source in legacy_cards:
            source.custom_owner_id = first_admin.id
            source.is_shared_template = True
            db.flush()

            referenced_user_ids = set()
            for model in (
                CollectionItem,
                WishlistItem,
                ProductCard,
                ProductLedgerEntry,
                TradeItem,
            ):
                referenced_user_ids.update(
                    user_id
                    for (user_id,) in db.query(model.user_id).filter(
                        model.card_id == source.id,
                        model.user_id.isnot(None),
                        model.user_id != first_admin.id,
                    ).distinct().all()
                )
            referenced_user_ids.update(
                user_id
                for (user_id,) in db.query(Binder.user_id).join(
                    BinderCard, BinderCard.binder_id == Binder.id
                ).filter(
                    BinderCard.card_id == source.id,
                    Binder.user_id.isnot(None),
                    Binder.user_id != first_admin.id,
                ).distinct().all()
            )

            source_values = {
                column.name: getattr(source, column.name)
                for column in Card.__table__.columns
                if column.name not in {
                    "id", "custom_owner_id", "is_shared_template",
                    "custom_source_card_id", "updated_at"
                }
            }
            for user_id in sorted(referenced_user_ids):
                clone = db.query(Card).filter(
                    Card.is_custom == True,
                    Card.custom_owner_id == user_id,
                    Card.custom_source_card_id == source.id,
                ).order_by(Card.id.asc()).first()
                if not clone:
                    clone_id = f"custom-{uuid4().hex}"
                    clone = Card(
                        **source_values,
                        id=clone_id,
                        custom_owner_id=user_id,
                        is_shared_template=False,
                        custom_source_card_id=source.id,
                    )
                    db.add(clone)
                    db.flush()
                    created_clones += 1

                    for history in db.query(PriceHistory).filter(
                        PriceHistory.card_id == source.id
                    ).all():
                        db.add(PriceHistory(
                            card_id=clone_id,
                            date=history.date,
                            price_low=history.price_low,
                            price_mid=history.price_mid,
                            price_high=history.price_high,
                            price_market=history.price_market,
                            price_trend=history.price_trend,
                        ))
                    for match in db.query(CustomCardMatch).filter(
                        CustomCardMatch.custom_card_id == source.id
                    ).all():
                        db.add(CustomCardMatch(
                            custom_card_id=clone_id,
                            api_card_id=match.api_card_id,
                            matched_at=match.matched_at,
                            status=match.status,
                        ))
                else:
                    clone_id = clone.id

                for model in (
                    CollectionItem,
                    WishlistItem,
                    ProductCard,
                    ProductLedgerEntry,
                    TradeItem,
                ):
                    db.query(model).filter(
                        model.card_id == source.id,
                        model.user_id == user_id,
                    ).update({"card_id": clone_id}, synchronize_session=False)

                binder_card_ids = [
                    binder_card_id
                    for (binder_card_id,) in db.query(BinderCard.id).join(
                        Binder, Binder.id == BinderCard.binder_id
                    ).filter(
                        BinderCard.card_id == source.id,
                        Binder.user_id == user_id,
                    ).all()
                ]
                if binder_card_ids:
                    db.query(BinderCard).filter(
                        BinderCard.id.in_(binder_card_ids)
                    ).update({"card_id": clone_id}, synchronize_session=False)

            migrated_cards += 1

        db.commit()
        logger.info(
            "migrate_custom_card_ownership: migrated %s card(s) and created %s clone(s)",
            migrated_cards,
            created_clones,
        )
    except Exception as e:
        db.rollback()
        logger.warning("migrate_custom_card_ownership: migration aborted: %s", e)
    finally:
        db.close()


def migrate_card_ids():
    """Migrate card IDs from plain TCGdex format (e.g. 'sv1-1') to composite format (e.g. 'sv1-1_de').

    This migration is idempotent — safe to run multiple times.
    Custom cards (is_custom=True) are skipped.
    """
    import logging
    from sqlalchemy import text as sql_text
    logger = logging.getLogger(__name__)

    db = SessionLocal()
    try:
        # Step 1: Find non-custom cards with old-format IDs (no supported language suffix)
        rows = [
            row for row in db.execute(sql_text(
                "SELECT id, lang FROM cards "
                "WHERE (is_custom IS NULL OR is_custom = FALSE)"
            )).fetchall()
            if not has_lang_suffix(row[0])
        ]

        if rows:
            logger.info(f"migrate_card_ids: migrating {len(rows)} card(s) to composite IDs...")

        for row in rows:
            old_id = row[0]
            lang = row[1] or "en"
            new_id = f"{old_id}_{lang}"
            try:
                # Update all FK references atomically, then the card itself
                db.execute(sql_text(
                    "UPDATE collection SET card_id = :new_id WHERE card_id = :old_id"
                ), {"new_id": new_id, "old_id": old_id})
                db.execute(sql_text(
                    "UPDATE wishlist SET card_id = :new_id WHERE card_id = :old_id"
                ), {"new_id": new_id, "old_id": old_id})
                db.execute(sql_text(
                    "UPDATE price_history SET card_id = :new_id WHERE card_id = :old_id"
                ), {"new_id": new_id, "old_id": old_id})
                db.execute(sql_text(
                    "UPDATE binder_cards SET card_id = :new_id WHERE card_id = :old_id"
                ), {"new_id": new_id, "old_id": old_id})
                db.execute(sql_text(
                    "UPDATE custom_card_matches SET custom_card_id = :new_id WHERE custom_card_id = :old_id"
                ), {"new_id": new_id, "old_id": old_id})
                db.execute(sql_text(
                    "UPDATE cards SET id = :new_id, tcg_card_id = :old_id WHERE id = :old_id"
                ), {"new_id": new_id, "old_id": old_id})
                db.commit()
            except Exception as e:
                db.rollback()
                logger.warning(f"migrate_card_ids: failed to migrate card '{old_id}': {e}")

        # Step 2: Backfill tcg_card_id for already-composite cards that have NULL tcg_card_id
        composite_rows = [
            row for row in db.execute(sql_text(
                "SELECT id FROM cards "
                "WHERE tcg_card_id IS NULL "
                "AND (is_custom IS NULL OR is_custom = FALSE)"
            )).fetchall()
            if has_lang_suffix(row[0])
        ]

        for row in composite_rows:
            composite_id = row[0]
            tcg_card_id, _ = strip_lang_suffix(composite_id)
            try:
                db.execute(sql_text(
                    "UPDATE cards SET tcg_card_id = :tcg_id WHERE id = :id"
                ), {"tcg_id": tcg_card_id, "id": composite_id})
                db.commit()
            except Exception as e:
                db.rollback()
                logger.warning(f"migrate_card_ids: failed to backfill tcg_card_id for '{composite_id}': {e}")

        if rows or composite_rows:
            logger.info("migrate_card_ids: migration complete")

    except Exception as e:
        db.rollback()
        import logging as _logging
        _logging.getLogger(__name__).warning(f"migrate_card_ids: migration aborted: {e}")
    finally:
        db.close()


def migrate_admin_user_settings(db) -> bool:
    """Move legacy global per-user settings to the first administrator.

    Environment credentials are deliberately not copied. Telegram values are
    resolved from the environment at read time, so a copy would leave a stale
    row behind when the environment is rotated. The Gemini key keeps its
    environment seed because the scanner reads it only from the user row.
    """
    from models import Setting, User, UserSetting

    admin = db.query(User).filter(User.role == "admin").first()
    if not admin:
        return False

    per_user_keys = {
        "language", "currency", "price_primary", "price_display",
        "telegram_bot_token", "telegram_chat_id", "telegram_enabled",
        "price_alerts_enabled", "price_alert_threshold",
        "gemini_api_key", "trainer_name", "portfolio_display_mode",
    }
    for key in per_user_keys:
        existing_user_setting = db.query(UserSetting).filter(
            UserSetting.user_id == admin.id, UserSetting.key == key
        ).first()
        if existing_user_setting:
            continue
        global_row = db.query(Setting).filter(Setting.key == key).first()
        if global_row:
            db.add(UserSetting(user_id=admin.id, key=key, value=global_row.value))
        elif key == "gemini_api_key":
            value = os.environ.get("GEMINI_API_KEY", "")
            if value:
                db.add(UserSetting(user_id=admin.id, key=key, value=value))
    db.commit()
    return True


def init_db(*, enable_oidc_schema: bool | None = None):
    """Initialize the database: create tables, run migrations, seed settings.

    ``enable_oidc_schema`` gates the two OIDC schema boundaries. A fresh database
    already has the correct shape from ``create_all``; the extra migrations only
    matter for databases created by an earlier release, and running them in local
    mode would abort startup on an existing SQLite database whose
    ``users.hashed_password`` is still NOT NULL.

    ``None`` (the default) resolves the configured policy here, so a caller that
    omits the keyword cannot under-migrate a database that this process will then
    serve with OIDC enabled.
    """
    if enable_oidc_schema is None:
        from services.auth_policy import load_auth_policy

        enable_oidc_schema = load_auth_policy().oidc is not None

    from models import Base as ModelBase, Setting, User
    ModelBase.metadata.create_all(bind=engine)

    # Run lightweight schema migrations (idempotent, PostgreSQL only)
    try:
        with engine.connect() as conn:
            _run_migrations(conn)
    except Exception:
        pass  # Non-blocking — may not be needed on fresh installs

    if enable_oidc_schema:
        # Authentication schema is a security boundary: OIDC identity uniqueness
        # and nullable password hashes must be present before any traffic is
        # served. It is deliberately outside the legacy error-swallowing loop
        # above so a failure aborts startup instead of serving an unconstrained
        # authentication schema.
        migrate_oidc_auth_schema()
        # Transaction persistence is the second half of the same fail-fast
        # boundary: OIDC login/link callbacks must never run without a shared,
        # one-use, browser-bound transaction store. Identity schema first, then
        # transactions.
        migrate_oidc_transaction_schema()

    # Migrate card IDs to composite format (idempotent)
    try:
        migrate_card_ids()
    except Exception:
        pass  # Non-blocking

    # Unlike historical cleanup migrations, this is a data-integrity boundary:
    # ambiguous stored variants must stop startup rather than silently changing
    # their pricing meaning or leaving the database unconstrained.
    harden_collection_variant_constraints()

    # Link old card-level collection binder rows to exact owned rows.
    try:
        migrate_legacy_collection_binder_entries()
    except Exception:
        pass  # Non-blocking

    # Isolate every user's references to legacy global manual cards.
    try:
        migrate_custom_card_ownership()
    except Exception:
        pass  # Non-blocking

    # Initialize default settings (INSERT IF NOT EXISTS)
    db = SessionLocal()
    try:
        for key, value in DEFAULT_SETTINGS.items():
            existing = db.query(Setting).filter(Setting.key == key).first()
            if not existing:
                if key == "tcgdex_sync_languages":
                    value = _normalize_tcgdex_sync_languages(
                        os.environ.get("TCGDEX_SYNC_LANGUAGES", value)
                    )
                db.add(Setting(key=key, value=str(value)))
        db.commit()
    except Exception:
        db.rollback()

    # Keep upgraded installs' legacy Pocket rows correctly flagged for visibility filters.
    try:
        from services.digital_sets import refresh_digital_catalogue_flags
        result = refresh_digital_catalogue_flags(db)
        db.commit()
        if result["sets_marked"] or result["cards_marked"]:
            logger.info(
                "Digital catalogue startup cleanup marked %s sets and %s cards",
                result["sets_marked"],
                result["cards_marked"],
            )
    except Exception as e:
        db.rollback()
        logger.warning("Digital catalogue flag refresh: %s", e)

    # v42: Move legacy global per-user settings to the first admin. Environment
    # credentials are resolved at read time instead of being copied into rows.
    try:
        migrate_admin_user_settings(db)
    except Exception as e:
        db.rollback()
        logger.warning("User settings migration: %s", e)
    finally:
        db.close()


def get_setting(key: str, default=None):
    """Get a single setting value from the database."""
    db = SessionLocal()
    try:
        from models import Setting
        row = db.query(Setting).filter(Setting.key == key).first()
        return row.value if row else default
    finally:
        db.close()


def save_setting(key: str, value):
    """Create or update a single setting value in the database."""
    db = SessionLocal()
    try:
        from models import Setting
        row = db.query(Setting).filter(Setting.key == key).first()
        if row:
            row.value = str(value)
        else:
            db.add(Setting(key=key, value=str(value)))
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
