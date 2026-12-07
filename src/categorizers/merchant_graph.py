"""Curated merchant knowledge graph for Tier 2 transaction categorization.

This module provides a relational knowledge graph mapping canonical merchants to
their known text aliases, UPI VPA local-part prefixes, assigned expense categories,
and payment aggregator status.

Data Structure:
Each `MerchantNode` contains:
- `aliases`: Normalized text tokens and substrings identifying this brand.
- `vpa_locals`: Normalized UPI VPA local-part prefixes (before '@').
- `category`: The canonical TransactionCategory assigned to this merchant.
- `is_aggregator`: True if the merchant is a payment gateway / QR aggregator
  (e.g., Paytm QR, Razorpay) where the underlying end-merchant is masked.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.entity_resolution.aliases import CanonicalMerchant
from src.models.transaction import TransactionCategory


@dataclass(frozen=True)
class MerchantNode:
    """Curated entity node in the merchant knowledge graph."""

    aliases: frozenset[str]
    vpa_locals: frozenset[str]
    category: TransactionCategory
    is_aggregator: bool = False


# ==============================================================================
# Curated Merchant Knowledge Graph
# Spans dining, groceries, transport, shopping, utilities, entertainment & aggregators
# ==============================================================================

MERCHANT_GRAPH: dict[CanonicalMerchant, MerchantNode] = {
    # --- Food & Dining ---
    CanonicalMerchant.SWIGGY: MerchantNode(
        aliases=frozenset({"SWIGGY", "BUNDL", "INSTAMART"}),
        vpa_locals=frozenset({"SWIGGY", "SWIGGYINSTAMART"}),
        category=TransactionCategory.DINING,
        is_aggregator=False,
    ),
    CanonicalMerchant.ZOMATO: MerchantNode(
        aliases=frozenset({"ZOMATO", "ETERNAL"}),
        vpa_locals=frozenset({"ZOMATO"}),
        category=TransactionCategory.DINING,
        is_aggregator=False,
    ),
    CanonicalMerchant.DOMINOS: MerchantNode(
        aliases=frozenset({"DOMINOS", "DOMINOS PIZZA", "JUBILANT", "JUBILANT FOODWORKS"}),
        vpa_locals=frozenset({"DOMINOS", "JUBILANT"}),
        category=TransactionCategory.DINING,
        is_aggregator=False,
    ),
    CanonicalMerchant.MCDONALDS: MerchantNode(
        aliases=frozenset({"MCDONALDS", "HARDCASTLE", "WESTLIFE"}),
        vpa_locals=frozenset({"MCDONALDS"}),
        category=TransactionCategory.DINING,
        is_aggregator=False,
    ),
    CanonicalMerchant.KFC: MerchantNode(
        aliases=frozenset({"KFC", "DEVYANI", "SAPPHIRE FOODS"}),
        vpa_locals=frozenset({"KFC"}),
        category=TransactionCategory.DINING,
        is_aggregator=False,
    ),
    CanonicalMerchant.STARBUCKS: MerchantNode(
        aliases=frozenset({"STARBUCKS", "TATA STARBUCKS"}),
        vpa_locals=frozenset({"STARBUCKS"}),
        category=TransactionCategory.DINING,
        is_aggregator=False,
    ),
    # --- Transport & Travel ---
    CanonicalMerchant.UBER: MerchantNode(
        aliases=frozenset({"UBER", "UBER INDIA", "UBER BV", "UBER TRIP"}),
        vpa_locals=frozenset({"UBER"}),
        category=TransactionCategory.TRANSPORT,
        is_aggregator=False,
    ),
    CanonicalMerchant.OLA: MerchantNode(
        aliases=frozenset({"OLA", "OLACABS", "ANI TECHNOLOGIES"}),
        vpa_locals=frozenset({"OLA", "OLACABS"}),
        category=TransactionCategory.TRANSPORT,
        is_aggregator=False,
    ),
    CanonicalMerchant.RAPIDO: MerchantNode(
        aliases=frozenset({"RAPIDO", "ROPPEN", "ROPPEN TRANSPORTATION"}),
        vpa_locals=frozenset({"RAPIDO"}),
        category=TransactionCategory.TRANSPORT,
        is_aggregator=False,
    ),
    CanonicalMerchant.IRCTC: MerchantNode(
        aliases=frozenset({"IRCTC", "INDIAN RAILWAYS", "IRCTC TICKETING"}),
        vpa_locals=frozenset({"IRCTC"}),
        category=TransactionCategory.TRANSPORT,
        is_aggregator=False,
    ),
    CanonicalMerchant.METRO: MerchantNode(
        aliases=frozenset({"METRO", "DMRC", "BMRCL", "DELHI METRO", "BANGALORE METRO"}),
        vpa_locals=frozenset({"DMRC", "BMRCL", "DELHIMETRO"}),
        category=TransactionCategory.TRANSPORT,
        is_aggregator=False,
    ),
    # --- Groceries & Quick Commerce ---
    CanonicalMerchant.BIGBASKET: MerchantNode(
        aliases=frozenset({"BIGBASKET", "SUPERMARKET GROCERY"}),
        vpa_locals=frozenset({"BIGBASKET", "BBDAY"}),
        category=TransactionCategory.GROCERIES,
        is_aggregator=False,
    ),
    CanonicalMerchant.BLINKIT: MerchantNode(
        aliases=frozenset({"BLINKIT", "BLINK COMMERCE"}),
        vpa_locals=frozenset({"BLINKIT"}),
        category=TransactionCategory.GROCERIES,
        is_aggregator=False,
    ),
    CanonicalMerchant.ZEPTO: MerchantNode(
        aliases=frozenset({"ZEPTO", "KIRANAKART"}),
        vpa_locals=frozenset({"ZEPTO"}),
        category=TransactionCategory.GROCERIES,
        is_aggregator=False,
    ),
    CanonicalMerchant.DMART: MerchantNode(
        aliases=frozenset({"DMART", "D MART", "AVENUE SUPERMARTS"}),
        vpa_locals=frozenset({"DMART", "AVENUESUPERMARTS"}),
        category=TransactionCategory.GROCERIES,
        is_aggregator=False,
    ),
    CanonicalMerchant.GROFER: MerchantNode(
        aliases=frozenset({"GROFER", "GROFERS"}),
        vpa_locals=frozenset({"GROFERS"}),
        category=TransactionCategory.GROCERIES,
        is_aggregator=False,
    ),
    CanonicalMerchant.JIO_MART: MerchantNode(
        aliases=frozenset({"JIOMART", "JIO MART"}),
        vpa_locals=frozenset({"JIOMART"}),
        category=TransactionCategory.GROCERIES,
        is_aggregator=False,
    ),
    # --- Shopping & E-Commerce ---
    CanonicalMerchant.AMAZON: MerchantNode(
        aliases=frozenset({"AMAZON", "AMZN", "AMZN MKTP", "AMAZON PAY", "AMAZON SELLER"}),
        vpa_locals=frozenset({"AMAZONPAY", "AMAZON"}),
        category=TransactionCategory.SHOPPING,
        is_aggregator=False,
    ),
    CanonicalMerchant.FLIPKART: MerchantNode(
        aliases=frozenset({"FLIPKART", "FKART", "FLIPKART PAYMENTS", "FLIPKART INTERNET"}),
        vpa_locals=frozenset({"FLIPKART"}),
        category=TransactionCategory.SHOPPING,
        is_aggregator=False,
    ),
    CanonicalMerchant.MYNTRA: MerchantNode(
        aliases=frozenset({"MYNTRA", "MYNTRA DESIGNS"}),
        vpa_locals=frozenset({"MYNTRA"}),
        category=TransactionCategory.SHOPPING,
        is_aggregator=False,
    ),
    CanonicalMerchant.AJIO: MerchantNode(
        aliases=frozenset({"AJIO", "RELIANCE RETAIL"}),
        vpa_locals=frozenset({"AJIO"}),
        category=TransactionCategory.SHOPPING,
        is_aggregator=False,
    ),
    CanonicalMerchant.NYKAA: MerchantNode(
        aliases=frozenset({"NYKAA", "FSN E-COMMERCE", "FSN ECOMMERCE"}),
        vpa_locals=frozenset({"NYKAA"}),
        category=TransactionCategory.SHOPPING,
        is_aggregator=False,
    ),
    # --- Utilities & Telecom ---
    CanonicalMerchant.JIO: MerchantNode(
        aliases=frozenset({"JIO", "RELIANCE JIO", "JIO PREPAID"}),
        vpa_locals=frozenset({"JIO", "RELIANCEJIO"}),
        category=TransactionCategory.UTILITIES,
        is_aggregator=False,
    ),
    CanonicalMerchant.AIRTEL: MerchantNode(
        aliases=frozenset({"AIRTEL", "BHARTI AIRTEL"}),
        vpa_locals=frozenset({"AIRTEL", "BHARTIAIRTEL"}),
        category=TransactionCategory.UTILITIES,
        is_aggregator=False,
    ),
    CanonicalMerchant.VI: MerchantNode(
        aliases=frozenset({"VI", "VODAFONE", "IDEA", "VODAFONE IDEA"}),
        vpa_locals=frozenset({"VODAFONE", "IDEA", "VI"}),
        category=TransactionCategory.UTILITIES,
        is_aggregator=False,
    ),
    CanonicalMerchant.BSNL: MerchantNode(
        aliases=frozenset({"BSNL"}),
        vpa_locals=frozenset({"BSNL"}),
        category=TransactionCategory.UTILITIES,
        is_aggregator=False,
    ),
    CanonicalMerchant.TATA_POWER: MerchantNode(
        aliases=frozenset({"TATA POWER", "TATAPOWER"}),
        vpa_locals=frozenset({"TATAPOWER"}),
        category=TransactionCategory.UTILITIES,
        is_aggregator=False,
    ),
    CanonicalMerchant.BESCOM: MerchantNode(
        aliases=frozenset({"BESCOM"}),
        vpa_locals=frozenset({"BESCOM"}),
        category=TransactionCategory.UTILITIES,
        is_aggregator=False,
    ),
    # --- Entertainment & Subscriptions ---
    CanonicalMerchant.NETFLIX: MerchantNode(
        aliases=frozenset({"NETFLIX", "NETFLIX ENTERTAINMENT"}),
        vpa_locals=frozenset({"NETFLIX"}),
        category=TransactionCategory.ENTERTAINMENT,
        is_aggregator=False,
    ),
    CanonicalMerchant.AMAZON_PRIME: MerchantNode(
        aliases=frozenset({"AMAZON PRIME", "PRIME VIDEO"}),
        vpa_locals=frozenset({"PRIMEVIDEO"}),
        category=TransactionCategory.ENTERTAINMENT,
        is_aggregator=False,
    ),
    CanonicalMerchant.HOTSTAR: MerchantNode(
        aliases=frozenset({"HOTSTAR", "DISNEY HOTSTAR", "DISNEY+ HOTSTAR", "NOVI DIGITAL"}),
        vpa_locals=frozenset({"HOTSTAR"}),
        category=TransactionCategory.ENTERTAINMENT,
        is_aggregator=False,
    ),
    CanonicalMerchant.SPOTIFY: MerchantNode(
        aliases=frozenset({"SPOTIFY", "SPOTIFY INDIA"}),
        vpa_locals=frozenset({"SPOTIFY"}),
        category=TransactionCategory.ENTERTAINMENT,
        is_aggregator=False,
    ),
    # --- Payment Aggregators & Gateways (is_aggregator=True) ---
    CanonicalMerchant.PAYTM: MerchantNode(
        aliases=frozenset({"PAYTM", "PAYTMQR", "ONE97"}),
        vpa_locals=frozenset({"PAYTM", "PAYTMQR"}),
        category=TransactionCategory.OTHER,
        is_aggregator=True,
    ),
    CanonicalMerchant.PHONEPE: MerchantNode(
        aliases=frozenset({"PHONEPE"}),
        vpa_locals=frozenset({"PHONEPE"}),
        category=TransactionCategory.OTHER,
        is_aggregator=True,
    ),
    CanonicalMerchant.GPAY: MerchantNode(
        aliases=frozenset({"GPAY", "GOOGLE PAY", "GOOGLEPAY"}),
        vpa_locals=frozenset({"GPAY", "GOOGLEPAY"}),
        category=TransactionCategory.OTHER,
        is_aggregator=True,
    ),
    CanonicalMerchant.RAZORPAY: MerchantNode(
        aliases=frozenset({"RAZORPAY", "RZP"}),
        vpa_locals=frozenset({"RAZORPAY", "RZP"}),
        category=TransactionCategory.OTHER,
        is_aggregator=True,
    ),
    CanonicalMerchant.BILLDESK: MerchantNode(
        aliases=frozenset({"BILLDESK", "INDIAIDEAS"}),
        vpa_locals=frozenset({"BILLDESK"}),
        category=TransactionCategory.OTHER,
        is_aggregator=True,
    ),
    CanonicalMerchant.CASHFREE: MerchantNode(
        aliases=frozenset({"CASHFREE"}),
        vpa_locals=frozenset({"CASHFREE"}),
        category=TransactionCategory.OTHER,
        is_aggregator=True,
    ),
    CanonicalMerchant.INSTAMOJO: MerchantNode(
        aliases=frozenset({"INSTAMOJO"}),
        vpa_locals=frozenset({"INSTAMOJO"}),
        category=TransactionCategory.OTHER,
        is_aggregator=True,
    ),
}
