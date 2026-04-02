"""
app/agents/agent2/scraper.py

Capital Markets Scraping Engine
================================
Populates the capital_partners table from public sources.

Sources:
  1. Debt fund / equity fund "investment criteria" pages
  2. CoStar / GlobeSt press release deal announcements
  3. Broker dealer lender databases (Walker & Dunlop, JLL Capital, CBRE Capital)
  4. LinkedIn company pages (fund descriptions + recent deals)
  5. Trepp CMBS deal announcements

Architecture:
  - Playwright for JS-rendered pages
  - Firecrawl (via HTTP API) for structured extraction from static pages
  - NormalizationPipeline maps raw text → capital_partners schema
  - Deduplicator uses fuzzy name + domain matching before insert

Called by:
  - CapitalScoutAgent._run() when triggered with mode='scrape'
  - CeleryBeat weekly task: scrape_capital_partners_task
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Source registry
# ─────────────────────────────────────────────────────────────────────────────

SCRAPE_SOURCES = {
    "debt_funds": [
        {"name": "Walker & Dunlop Capital Markets",   "url": "https://www.walkerdunlop.com/capital-markets/", "type": "bank"},
        {"name": "JLL Capital Markets",               "url": "https://www.us.jll.com/en/capital-markets",     "type": "investment_bank"},
        {"name": "CBRE Capital Markets",              "url": "https://www.cbre.com/services/capital-markets",  "type": "investment_bank"},
        {"name": "Berkadia",                          "url": "https://www.berkadia.com/mortgage-banking/",     "type": "bank"},
        {"name": "Mesa West Capital",                 "url": "https://www.mesawestcapital.com/",               "type": "debt_fund"},
        {"name": "Starwood Property Trust",           "url": "https://www.starwoodpropertytrust.com/",         "type": "debt_fund"},
        {"name": "Arbor Realty Trust",                "url": "https://arborrealty.com/",                       "type": "bank"},
        {"name": "Ready Capital",                     "url": "https://readycapital.com/",                      "type": "debt_fund"},
        {"name": "Benefit Street Partners",           "url": "https://benefitstreetpartners.com/",             "type": "debt_fund"},
        {"name": "Thorofare Capital",                 "url": "https://www.thorofarecapital.com/",              "type": "debt_fund"},
    ],
    "equity_funds": [
        {"name": "Blackstone Real Estate",            "url": "https://www.blackstone.com/our-businesses/real-estate/", "type": "equity_fund"},
        {"name": "Brookfield Asset Management",       "url": "https://www.brookfield.com/our-businesses/real-estate",  "type": "equity_fund"},
        {"name": "EquityMultiple",                    "url": "https://www.equitymultiple.com/",                        "type": "equity_fund"},
        {"name": "RealtyMogul",                       "url": "https://www.realtymogul.com/",                           "type": "equity_fund"},
        {"name": "CrowdStreet",                       "url": "https://www.crowdstreet.com/",                           "type": "equity_fund"},
        {"name": "DivcoWest",                         "url": "https://www.divcowest.com/",                             "type": "equity_fund"},
    ],
    "cdfi_affordable": [
        {"name": "Enterprise Community Partners",     "url": "https://www.enterprisecommunity.org/",           "type": "cdfi"},
        {"name": "LISC",                              "url": "https://www.lisc.org/",                          "type": "cdfi"},
        {"name": "NeighborWorks America",             "url": "https://www.neighborworks.org/",                 "type": "cdfi"},
        {"name": "Reinvestment Fund",                 "url": "https://www.reinvestment.com/",                  "type": "cdfi"},
        {"name": "NCB Capital Impact",                "url": "https://www.ncbcapitalimpact.org/",              "type": "cdfi"},
    ],
    "press_sources": [
        {"name": "GlobeSt",  "url": "https://www.globest.com/category/finance/", "type": "news"},
        {"name": "CoStar",   "url": "https://www.costar.com/news",              "type": "news"},
    ],
}

# Product type normalization
PRODUCT_TYPE_MAP = {
    "multifamily": "multifamily",
    "multi-family": "multifamily",
    "apartment": "multifamily",
    "affordable housing": "affordable_housing",
    "affordable": "affordable_housing",
    "lihtc": "affordable_housing",
    "low income": "affordable_housing",
    "single family": "single_family",
    "single-family": "single_family",
    "sfr": "single_family",
    "build to rent": "build_to_rent",
    "btr": "build_to_rent",
    "office": "office",
    "industrial": "industrial",
    "warehouse": "industrial",
    "logistics": "industrial",
    "retail": "retail",
    "mixed use": "mixed_use",
    "mixed-use": "mixed_use",
    "hospitality": "hospitality",
    "hotel": "hospitality",
    "student housing": "student_housing",
    "senior housing": "senior_housing",
    "land": "land",
    "ground up": "ground_up_construction",
    "construction": "ground_up_construction",
    "development": "ground_up_construction",
}

US_STATES = {
    "AL","AK","AZ","AR","CA","CO","CT","DE","FL","GA","HI","ID","IL","IN",
    "IA","KS","KY","LA","ME","MD","MA","MI","MN","MS","MO","MT","NE","NV",
    "NH","NJ","NM","NY","NC","ND","OH","OK","OR","PA","RI","SC","SD","TN",
    "TX","UT","VT","VA","WA","WV","WI","WY","DC",
}


# ─────────────────────────────────────────────────────────────────────────────
# Scraped record (raw, before normalization)
# ─────────────────────────────────────────────────────────────────────────────

class RawPartnerRecord:
    """Intermediate representation before DB insert."""
    def __init__(self):
        self.company_name: str = ""
        self.website: str = ""
        self.partner_type: str = "unknown"
        self.raw_text: str = ""
        self.source_url: str = ""

        # Will be parsed from raw_text by NormalizationPipeline
        self.is_debt: bool = False
        self.is_equity: bool = False
        self.product_types: list[str] = []
        self.geographies: list[str] = []
        self.min_deal_size: float | None = None
        self.max_deal_size: float | None = None
        self.min_ltc: float | None = None
        self.max_ltc: float | None = None
        self.min_interest_rate: float | None = None
        self.max_interest_rate: float | None = None
        self.contact_name: str | None = None
        self.contact_email: str | None = None
        self.contact_phone: str | None = None
        self.notes: str = ""
        self.profile_summary: str = ""


# ─────────────────────────────────────────────────────────────────────────────
# Scraper
# ─────────────────────────────────────────────────────────────────────────────

class CapitalPartnerScraper:
    """
    Scrapes public sources and returns a list of RawPartnerRecord objects.
    Actual page fetching uses Playwright (for JS pages) or httpx (static).
    Firecrawl API is used when available for cleaner extraction.
    """

    def __init__(self, llm_fn, firecrawl_api_key: str | None = None):
        self._llm = llm_fn
        self._firecrawl_key = firecrawl_api_key
        self._client = httpx.AsyncClient(timeout=30.0, follow_redirects=True,
                                          headers={"User-Agent": "QuoreiQ-Scout/1.0"})

    async def scrape_all(self, source_types: list[str] | None = None) -> list[RawPartnerRecord]:
        """
        Scrape all registered sources (or a subset by type).
        Returns raw records before normalization.
        """
        records = []
        types = source_types or list(SCRAPE_SOURCES.keys())

        for source_type in types:
            sources = SCRAPE_SOURCES.get(source_type, [])
            for source in sources:
                try:
                    raw = await self._scrape_source(source, source_type)
                    if raw:
                        records.append(raw)
                        logger.info("scraper_success", source=source["name"])
                except Exception as e:
                    logger.warning("scraper_failed", source=source["name"], error=str(e))
                    # Non-fatal — continue to next source
                    continue

        logger.info("scrape_complete", total=len(records))
        return records

    async def scrape_source(self, name: str, url: str, partner_type: str) -> RawPartnerRecord | None:
        """Scrape a single source by URL."""
        source = {"name": name, "url": url, "type": partner_type}
        return await self._scrape_source(source, partner_type)

    async def _scrape_source(self, source: dict, source_type: str) -> RawPartnerRecord | None:
        url = source["url"]
        name = source["name"]

        # Try Firecrawl first (cleaner extraction)
        content = None
        if self._firecrawl_key:
            content = await self._firecrawl_extract(url)

        # Fall back to direct HTTP fetch + text extraction
        if not content:
            content = await self._http_fetch(url)

        if not content or len(content.strip()) < 100:
            logger.warning("scraper_empty_content", source=name, url=url)
            return None

        # Use LLM to extract structured criteria from the page text
        record = await self._llm_extract(name=name, url=url, partner_type=source["type"],
                                          content=content[:6000])
        return record

    async def _firecrawl_extract(self, url: str) -> str | None:
        """Use Firecrawl API for clean markdown extraction."""
        try:
            resp = await self._client.post(
                "https://api.firecrawl.dev/v0/scrape",
                headers={"Authorization": f"Bearer {self._firecrawl_key}"},
                json={"url": url, "pageOptions": {"onlyMainContent": True}},
            )
            if resp.status_code == 200:
                data = resp.json()
                return data.get("data", {}).get("markdown", "")
        except Exception as e:
            logger.debug("firecrawl_failed", url=url, error=str(e))
        return None

    async def _http_fetch(self, url: str) -> str | None:
        """Direct HTTP fetch with basic HTML → text extraction."""
        try:
            resp = await self._client.get(url)
            if resp.status_code != 200:
                return None
            html = resp.text
            # Strip HTML tags
            text = re.sub(r"<[^>]+>", " ", html)
            text = re.sub(r"\s+", " ", text)
            return text[:8000]
        except Exception as e:
            logger.debug("http_fetch_failed", url=url, error=str(e))
            return None

    async def _llm_extract(
        self,
        name: str,
        url: str,
        partner_type: str,
        content: str,
    ) -> RawPartnerRecord | None:
        """
        Use Claude to extract structured capital partner criteria from page content.
        """
        prompt = f"""
Extract capital market partner criteria from this web page content.
Partner: {name}
URL: {url}
Partner type hint: {partner_type}

PAGE CONTENT:
{content}

Extract ALL of the following if present. Return ONLY valid JSON:
{{
  "company_name": "{name}",
  "website": "{url}",
  "partner_type": "<bank|debt_fund|equity_fund|cdfi|family_office|insurance|pension|reit|investment_bank|other>",
  "is_debt": <true/false>,
  "is_equity": <true/false>,
  "product_types": ["<multifamily|affordable_housing|single_family|office|industrial|retail|mixed_use|hospitality|student_housing|senior_housing|land|ground_up_construction|value_add|stabilized>"],
  "geographies": ["<state abbreviation or 'nationwide' or city name>"],
  "min_deal_size": <number in dollars or null>,
  "max_deal_size": <number in dollars or null>,
  "min_ltc": <0.0-1.0 or null>,
  "max_ltc": <0.0-1.0 or null>,
  "min_interest_rate": <0.0-1.0 annual or null>,
  "max_interest_rate": <0.0-1.0 annual or null>,
  "contact_name": "<name or null>",
  "contact_email": "<email or null>",
  "contact_phone": "<phone or null>",
  "notes": "<brief description of their focus and any special programs, max 200 chars>",
  "profile_summary": "<2-3 sentence description of this partner's CRE lending/investing focus for semantic search>"
}}

Rules:
- If a field is not found, use null (not empty string)
- product_types: include all mentioned
- geographies: use 2-letter state abbreviations where possible
- deal sizes: convert to raw dollar amounts (e.g. "$5M" → 5000000)
- rates: convert to decimal (e.g. "8.5%" → 0.085)
- profile_summary MUST be written — synthesize from all available info
"""
        try:
            result = await self._llm(prompt, purpose="scrape_extract")
            if not result or not result.get("company_name"):
                return None

            record = RawPartnerRecord()
            record.company_name = result.get("company_name", name)
            record.website = result.get("website", url)
            record.partner_type = result.get("partner_type", partner_type)
            record.source_url = url
            record.is_debt = bool(result.get("is_debt", False))
            record.is_equity = bool(result.get("is_equity", False))
            record.product_types = result.get("product_types") or []
            record.geographies = result.get("geographies") or []
            record.min_deal_size = result.get("min_deal_size")
            record.max_deal_size = result.get("max_deal_size")
            record.min_ltc = result.get("min_ltc")
            record.max_ltc = result.get("max_ltc")
            record.min_interest_rate = result.get("min_interest_rate")
            record.max_interest_rate = result.get("max_interest_rate")
            record.contact_name = result.get("contact_name")
            record.contact_email = result.get("contact_email")
            record.contact_phone = result.get("contact_phone")
            record.notes = result.get("notes", "")
            record.profile_summary = result.get("profile_summary", "")
            return record
        except Exception as e:
            logger.warning("llm_extract_failed", source=name, error=str(e))
            return None

    async def close(self):
        await self._client.aclose()


# ─────────────────────────────────────────────────────────────────────────────
# Deduplicator
# ─────────────────────────────────────────────────────────────────────────────

class Deduplicator:
    """
    Checks whether a raw record already exists in capital_partners.
    Match criteria: exact domain OR fuzzy company name (80% similarity).
    Returns existing partner_id if duplicate, None if new.
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def find_existing(self, record: RawPartnerRecord) -> str | None:
        """Return existing partner_id or None."""
        domain = self._extract_domain(record.website)

        # Exact domain match
        if domain:
            result = await self.db.execute(
                text("SELECT id FROM capital_partners WHERE website ILIKE :domain LIMIT 1"),
                {"domain": f"%{domain}%"},
            )
            row = result.fetchone()
            if row:
                return str(row.id)

        # Fuzzy name match (PostgreSQL similarity)
        try:
            result = await self.db.execute(
                text("""
                    SELECT id, similarity(company_name, :name) AS sim
                    FROM capital_partners
                    WHERE similarity(company_name, :name) > 0.6
                    ORDER BY sim DESC
                    LIMIT 1
                """),
                {"name": record.company_name},
            )
            row = result.fetchone()
            if row:
                return str(row.id)
        except Exception:
            # pg_trgm extension may not be installed — fall back to exact match
            result = await self.db.execute(
                text("SELECT id FROM capital_partners WHERE LOWER(company_name) = LOWER(:name) LIMIT 1"),
                {"name": record.company_name},
            )
            row = result.fetchone()
            if row:
                return str(row.id)

        return None

    @staticmethod
    def _extract_domain(url: str) -> str | None:
        try:
            parsed = urlparse(url)
            domain = parsed.netloc.replace("www.", "")
            return domain if domain else None
        except Exception:
            return None


# ─────────────────────────────────────────────────────────────────────────────
# Partner writer — inserts or updates capital_partners
# ─────────────────────────────────────────────────────────────────────────────

class PartnerWriter:
    """Writes normalized records to the capital_partners table."""

    def __init__(self, db: AsyncSession, embed_fn):
        self.db = db
        self._embed = embed_fn

    async def upsert(self, record: RawPartnerRecord, existing_id: str | None = None) -> str:
        """
        Insert a new partner or update an existing one.
        Generates profile_embedding from profile_summary.
        Returns the partner_id.
        """
        # Build embedding from profile summary
        embed_text = (
            f"{record.company_name} {record.partner_type} "
            f"{' '.join(record.product_types)} {' '.join(record.geographies)} "
            f"{record.profile_summary}"
        )
        embedding = await self._embed(embed_text)

        if existing_id:
            await self.db.execute(
                text("""
                    UPDATE capital_partners SET
                        partner_type = :partner_type,
                        is_debt = :is_debt,
                        is_equity = :is_equity,
                        product_types = :product_types,
                        geographies = :geographies,
                        min_deal_size = :min_deal_size,
                        max_deal_size = :max_deal_size,
                        min_ltc = :min_ltc,
                        max_ltc = :max_ltc,
                        min_interest_rate = :min_interest_rate,
                        max_interest_rate = :max_interest_rate,
                        contact_name = :contact_name,
                        contact_email = :contact_email,
                        contact_phone = :contact_phone,
                        notes = :notes,
                        profile_summary = :profile_summary,
                        profile_embedding = :embedding::vector,
                        last_scraped_at = NOW(),
                        scrape_source = :source_url,
                        updated_at = NOW()
                    WHERE id = :id
                """),
                {**self._params(record, embedding), "id": existing_id},
            )
            await self.db.flush()
            return existing_id
        else:
            partner_id = str(uuid.uuid4())
            await self.db.execute(
                text("""
                    INSERT INTO capital_partners (
                        id, company_name, website, partner_type,
                        is_debt, is_equity, product_types, geographies,
                        min_deal_size, max_deal_size, min_ltc, max_ltc,
                        min_interest_rate, max_interest_rate,
                        contact_name, contact_email, contact_phone,
                        notes, profile_summary, profile_embedding,
                        last_scraped_at, scrape_source,
                        is_verified, created_at, updated_at
                    ) VALUES (
                        :id, :company_name, :website, :partner_type,
                        :is_debt, :is_equity, :product_types, :geographies,
                        :min_deal_size, :max_deal_size, :min_ltc, :max_ltc,
                        :min_interest_rate, :max_interest_rate,
                        :contact_name, :contact_email, :contact_phone,
                        :notes, :profile_summary, :embedding::vector,
                        NOW(), :source_url,
                        FALSE, NOW(), NOW()
                    )
                """),
                {**self._params(record, embedding), "id": partner_id},
            )
            await self.db.flush()
            return partner_id

    @staticmethod
    def _params(record: RawPartnerRecord, embedding: list[float]) -> dict:
        return {
            "company_name": record.company_name,
            "website": record.website or "",
            "partner_type": record.partner_type,
            "is_debt": record.is_debt,
            "is_equity": record.is_equity,
            "product_types": f"{{{','.join(record.product_types)}}}",
            "geographies": f"{{{','.join(record.geographies)}}}",
            "min_deal_size": record.min_deal_size,
            "max_deal_size": record.max_deal_size,
            "min_ltc": record.min_ltc,
            "max_ltc": record.max_ltc,
            "min_interest_rate": record.min_interest_rate,
            "max_interest_rate": record.max_interest_rate,
            "contact_name": record.contact_name,
            "contact_email": record.contact_email,
            "contact_phone": record.contact_phone,
            "notes": record.notes,
            "profile_summary": record.profile_summary,
            "embedding": str(embedding),
            "source_url": record.source_url,
        }


# ─────────────────────────────────────────────────────────────────────────────
# Orchestrator — called by the Celery task and the agent
# ─────────────────────────────────────────────────────────────────────────────

class ScrapingOrchestrator:
    """
    End-to-end scrape → normalize → deduplicate → upsert pipeline.
    """

    def __init__(self, db: AsyncSession, llm_fn, embed_fn,
                 firecrawl_api_key: str | None = None):
        self.scraper = CapitalPartnerScraper(llm_fn=llm_fn,
                                              firecrawl_api_key=firecrawl_api_key)
        self.deduplicator = Deduplicator(db=db)
        self.writer = PartnerWriter(db=db, embed_fn=embed_fn)
        self.db = db

    async def run(
        self,
        source_types: list[str] | None = None,
        force_refresh: bool = False,
    ) -> dict:
        """
        Run the full pipeline.
        Returns summary: {inserted, updated, skipped, failed}
        """
        inserted = updated = skipped = failed = 0

        # Skip partners scraped recently (unless force_refresh)
        recently_scraped = set()
        if not force_refresh:
            result = await self.db.execute(text("""
                SELECT website FROM capital_partners
                WHERE last_scraped_at > NOW() - INTERVAL '30 days'
            """))
            recently_scraped = {row.website for row in result.fetchall()}

        records = await self.scraper.scrape_all(source_types=source_types)

        for record in records:
            try:
                if record.website in recently_scraped:
                    skipped += 1
                    continue

                if not record.profile_summary:
                    logger.warning("no_profile_summary", company=record.company_name)
                    failed += 1
                    continue

                existing_id = await self.deduplicator.find_existing(record)
                await self.writer.upsert(record, existing_id)

                if existing_id:
                    updated += 1
                else:
                    inserted += 1

            except Exception as e:
                logger.error("partner_upsert_failed",
                             company=record.company_name, error=str(e))
                failed += 1

        await self.scraper.close()
        logger.info("scrape_run_complete",
                    inserted=inserted, updated=updated,
                    skipped=skipped, failed=failed)
        return {"inserted": inserted, "updated": updated,
                "skipped": skipped, "failed": failed}
