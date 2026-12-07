"""Canonical merchant taxonomy and alias mappings for entity resolution.

This module defines the canonical merchant entities recognized across Indian banking
and payment rails (Food, Transport, Groceries, Shopping, Utilities, Entertainment,
Finance/Aggregators) and provides a curated dictionary mapping messy narration tokens,
abbreviations, corporate names, and UPI handles to their canonical identities.
"""

from __future__ import annotations

from enum import StrEnum


class CanonicalMerchant(StrEnum):
    """Canonical merchant entities recognized by the resolution engine."""

    # Food & Dining
    SWIGGY = "Swiggy"
    ZOMATO = "Zomato"
    DOMINOS = "Domino's"
    MCDONALDS = "McDonald's"
    KFC = "KFC"
    STARBUCKS = "Starbucks"

    # Transport & Travel
    UBER = "Uber"
    OLA = "Ola"
    RAPIDO = "Rapido"
    IRCTC = "IRCTC"
    METRO = "Metro"

    # Groceries & Quick Commerce
    BIGBASKET = "BigBasket"
    BLINKIT = "Blinkit"
    ZEPTO = "Zepto"
    DMART = "DMart"
    GROFER = "Grofers"
    JIO_MART = "JioMart"

    # Shopping & E-Commerce
    AMAZON = "Amazon"
    FLIPKART = "Flipkart"
    MYNTRA = "Myntra"
    AJIO = "Ajio"
    NYKAA = "Nykaa"

    # Utilities & Telecom
    JIO = "Jio"
    AIRTEL = "Airtel"
    VI = "Vi"
    BSNL = "BSNL"
    TATA_POWER = "Tata Power"
    BESCOM = "BESCOM"

    # Entertainment & Subscriptions
    NETFLIX = "Netflix"
    AMAZON_PRIME = "Amazon Prime"
    HOTSTAR = "Disney+ Hotstar"
    SPOTIFY = "Spotify"

    # Finance, UPI Apps & Payment Aggregators
    PAYTM = "Paytm"
    PHONEPE = "PhonePe"
    GPAY = "Google Pay"
    RAZORPAY = "Razorpay"
    BILLDESK = "BillDesk"
    CASHFREE = "Cashfree"
    INSTAMOJO = "Instamojo"

    # Sentinel for Unresolved Counterparties
    UNKNOWN = "Unknown"


# Merchants that function primarily as payment aggregators/gateways where the ultimate
# payee is typically masked behind the aggregator settlement.
AGGREGATOR_MERCHANTS: frozenset[CanonicalMerchant] = frozenset(
    {
        CanonicalMerchant.PAYTM,
        CanonicalMerchant.RAZORPAY,
        CanonicalMerchant.BILLDESK,
        CanonicalMerchant.CASHFREE,
        CanonicalMerchant.INSTAMOJO,
    }
)

# Curated alias dictionary mapping normalized uppercase strings to CanonicalMerchant.
MERCHANT_ALIASES: dict[str, CanonicalMerchant] = {
    # --- Food & Dining ---
    "SWIGGY": CanonicalMerchant.SWIGGY,
    "BUNDL": CanonicalMerchant.SWIGGY,
    "BUNDL TECHNOLOGIES": CanonicalMerchant.SWIGGY,
    "SWIGGY INSTAMART": CanonicalMerchant.SWIGGY,
    "ZOMATO": CanonicalMerchant.ZOMATO,
    "ZOMATO MEDIA": CanonicalMerchant.ZOMATO,
    "ZOMATO LIMITED": CanonicalMerchant.ZOMATO,
    "DOMINOS": CanonicalMerchant.DOMINOS,
    "DOMINOS PIZZA": CanonicalMerchant.DOMINOS,
    "DOMINO'S": CanonicalMerchant.DOMINOS,
    "JUBILANT": CanonicalMerchant.DOMINOS,
    "JUBILANT FOODWORKS": CanonicalMerchant.DOMINOS,
    "MCDONALDS": CanonicalMerchant.MCDONALDS,
    "MCDONALD'S": CanonicalMerchant.MCDONALDS,
    "MCDONALD": CanonicalMerchant.MCDONALDS,
    "HARDCASTLE": CanonicalMerchant.MCDONALDS,
    "HARDCASTLE RESTAURANTS": CanonicalMerchant.MCDONALDS,
    "WESTLIFE": CanonicalMerchant.MCDONALDS,
    "WESTLIFE DEVELOPMENT": CanonicalMerchant.MCDONALDS,
    "KFC": CanonicalMerchant.KFC,
    "DEVYANI": CanonicalMerchant.KFC,
    "DEVYANI INTERNATIONAL": CanonicalMerchant.KFC,
    "SAPPHIRE FOODS": CanonicalMerchant.KFC,
    "STARBUCKS": CanonicalMerchant.STARBUCKS,
    "TATA STARBUCKS": CanonicalMerchant.STARBUCKS,
    # --- Transport & Travel ---
    "UBER": CanonicalMerchant.UBER,
    "UBER INDIA": CanonicalMerchant.UBER,
    "UBER BV": CanonicalMerchant.UBER,
    "UBER TRIP": CanonicalMerchant.UBER,
    "UBER EATS": CanonicalMerchant.UBER,
    "OLA": CanonicalMerchant.OLA,
    "OLACABS": CanonicalMerchant.OLA,
    "ANI TECHNOLOGIES": CanonicalMerchant.OLA,
    "RAPIDO": CanonicalMerchant.RAPIDO,
    "ROPPEN": CanonicalMerchant.RAPIDO,
    "ROPPEN TRANSPORTATION": CanonicalMerchant.RAPIDO,
    "IRCTC": CanonicalMerchant.IRCTC,
    "INDIAN RAILWAY": CanonicalMerchant.IRCTC,
    "INDIAN RAILWAYS": CanonicalMerchant.IRCTC,
    "IRCTC TICKETING": CanonicalMerchant.IRCTC,
    "METRO": CanonicalMerchant.METRO,
    "DMRC": CanonicalMerchant.METRO,
    "BMRC": CanonicalMerchant.METRO,
    "BMRCL": CanonicalMerchant.METRO,
    "MMRCL": CanonicalMerchant.METRO,
    "DELHI METRO": CanonicalMerchant.METRO,
    "BANGALORE METRO": CanonicalMerchant.METRO,
    # --- Groceries & Quick Commerce ---
    "BIGBASKET": CanonicalMerchant.BIGBASKET,
    "SUPERMARKET GROCERY": CanonicalMerchant.BIGBASKET,
    "SUPERMARKET GROCERY SUPPLIES": CanonicalMerchant.BIGBASKET,
    "BLINKIT": CanonicalMerchant.BLINKIT,
    "BLINK COMMERCE": CanonicalMerchant.BLINKIT,
    "GROFERS": CanonicalMerchant.GROFER,
    "GROFER": CanonicalMerchant.GROFER,
    "ZEPTO": CanonicalMerchant.ZEPTO,
    "KIRANAKART": CanonicalMerchant.ZEPTO,
    "DMART": CanonicalMerchant.DMART,
    "D MART": CanonicalMerchant.DMART,
    "AVENUE SUPERMARTS": CanonicalMerchant.DMART,
    "JIOMART": CanonicalMerchant.JIO_MART,
    "JIO MART": CanonicalMerchant.JIO_MART,
    # --- Shopping & E-Commerce ---
    "AMAZON": CanonicalMerchant.AMAZON,
    "AMZN": CanonicalMerchant.AMAZON,
    "AMZN MKTP": CanonicalMerchant.AMAZON,
    "AMAZON PAY": CanonicalMerchant.AMAZON,
    "AMAZON SELLER": CanonicalMerchant.AMAZON,
    "AMAZON SELLER SERVICES": CanonicalMerchant.AMAZON,
    "FLIPKART": CanonicalMerchant.FLIPKART,
    "FKART": CanonicalMerchant.FLIPKART,
    "FLIPKART PAYMENTS": CanonicalMerchant.FLIPKART,
    "FLIPKART INTERNET": CanonicalMerchant.FLIPKART,
    "MYNTRA": CanonicalMerchant.MYNTRA,
    "MYNTRA DESIGNS": CanonicalMerchant.MYNTRA,
    "AJIO": CanonicalMerchant.AJIO,
    "RELIANCE RETAIL": CanonicalMerchant.AJIO,
    "NYKAA": CanonicalMerchant.NYKAA,
    "FSN E-COMMERCE": CanonicalMerchant.NYKAA,
    "FSN ECOMMERCE": CanonicalMerchant.NYKAA,
    # --- Utilities & Telecom ---
    "JIO": CanonicalMerchant.JIO,
    "RELIANCE JIO": CanonicalMerchant.JIO,
    "JIO PREPAID": CanonicalMerchant.JIO,
    "AIRTEL": CanonicalMerchant.AIRTEL,
    "BHARTI AIRTEL": CanonicalMerchant.AIRTEL,
    "AIRTEL PAYMENTS BANK": CanonicalMerchant.AIRTEL,
    "VI": CanonicalMerchant.VI,
    "VODAFONE": CanonicalMerchant.VI,
    "IDEA": CanonicalMerchant.VI,
    "VODAFONE IDEA": CanonicalMerchant.VI,
    "BSNL": CanonicalMerchant.BSNL,
    "TATA POWER": CanonicalMerchant.TATA_POWER,
    "TATAPOWER": CanonicalMerchant.TATA_POWER,
    "BESCOM": CanonicalMerchant.BESCOM,
    # --- Entertainment & Subscriptions ---
    "NETFLIX": CanonicalMerchant.NETFLIX,
    "NETFLIX ENTERTAINMENT": CanonicalMerchant.NETFLIX,
    "AMAZON PRIME": CanonicalMerchant.AMAZON_PRIME,
    "PRIME VIDEO": CanonicalMerchant.AMAZON_PRIME,
    "HOTSTAR": CanonicalMerchant.HOTSTAR,
    "DISNEY HOTSTAR": CanonicalMerchant.HOTSTAR,
    "DISNEY+ HOTSTAR": CanonicalMerchant.HOTSTAR,
    "NOVI DIGITAL": CanonicalMerchant.HOTSTAR,
    "SPOTIFY": CanonicalMerchant.SPOTIFY,
    "SPOTIFY INDIA": CanonicalMerchant.SPOTIFY,
    # --- Finance, UPI Apps & Aggregators ---
    "PAYTM": CanonicalMerchant.PAYTM,
    "PAYTM PAYMENTS BANK": CanonicalMerchant.PAYTM,
    "ONE97": CanonicalMerchant.PAYTM,
    "ONE97 COMMUNICATIONS": CanonicalMerchant.PAYTM,
    "PAYTMQR": CanonicalMerchant.PAYTM,
    "PHONEPE": CanonicalMerchant.PHONEPE,
    "GPAY": CanonicalMerchant.GPAY,
    "GOOGLE PAY": CanonicalMerchant.GPAY,
    "GOOGLEPAY": CanonicalMerchant.GPAY,
    "RAZORPAY": CanonicalMerchant.RAZORPAY,
    "RAZORPAY SOFTWARE": CanonicalMerchant.RAZORPAY,
    "RZP": CanonicalMerchant.RAZORPAY,
    "BILLDESK": CanonicalMerchant.BILLDESK,
    "INDIAIDEAS": CanonicalMerchant.BILLDESK,
    "CASHFREE": CanonicalMerchant.CASHFREE,
    "CASHFREE PAYMENTS": CanonicalMerchant.CASHFREE,
    "INSTAMOJO": CanonicalMerchant.INSTAMOJO,
}
