"""Unit tests for UPI and POS merchant entity resolution layer (Task 2.4)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.cleaners.narration_cleaner import PaymentChannel
from src.entity_resolution import (
    AGGREGATOR_MERCHANTS,
    CanonicalMerchant,
    MerchantResolver,
    ResolutionResult,
    resolve_merchant,
)


class TestExactMatching:
    """Tests for Tier 1: exact string matching against canonical aliases."""

    @pytest.mark.parametrize(
        ("raw", "expected_merchant"),
        [
            ("SWIGGY", CanonicalMerchant.SWIGGY),
            ("ZOMATO", CanonicalMerchant.ZOMATO),
            ("DOMINOS", CanonicalMerchant.DOMINOS),
            ("MCDONALDS", CanonicalMerchant.MCDONALDS),
            ("KFC", CanonicalMerchant.KFC),
            ("STARBUCKS", CanonicalMerchant.STARBUCKS),
            ("UBER", CanonicalMerchant.UBER),
            ("OLA", CanonicalMerchant.OLA),
            ("RAPIDO", CanonicalMerchant.RAPIDO),
            ("IRCTC", CanonicalMerchant.IRCTC),
            ("METRO", CanonicalMerchant.METRO),
            ("BIGBASKET", CanonicalMerchant.BIGBASKET),
            ("BLINKIT", CanonicalMerchant.BLINKIT),
            ("ZEPTO", CanonicalMerchant.ZEPTO),
            ("DMART", CanonicalMerchant.DMART),
            ("GROFERS", CanonicalMerchant.GROFER),
            ("JIOMART", CanonicalMerchant.JIO_MART),
            ("AMAZON", CanonicalMerchant.AMAZON),
            ("FLIPKART", CanonicalMerchant.FLIPKART),
            ("MYNTRA", CanonicalMerchant.MYNTRA),
            ("AJIO", CanonicalMerchant.AJIO),
            ("NYKAA", CanonicalMerchant.NYKAA),
            ("JIO", CanonicalMerchant.JIO),
            ("AIRTEL", CanonicalMerchant.AIRTEL),
            ("VI", CanonicalMerchant.VI),
            ("BSNL", CanonicalMerchant.BSNL),
            ("TATA POWER", CanonicalMerchant.TATA_POWER),
            ("BESCOM", CanonicalMerchant.BESCOM),
            ("NETFLIX", CanonicalMerchant.NETFLIX),
            ("AMAZON PRIME", CanonicalMerchant.AMAZON_PRIME),
            ("HOTSTAR", CanonicalMerchant.HOTSTAR),
            ("SPOTIFY", CanonicalMerchant.SPOTIFY),
        ],
    )
    def test_canonical_brand_exact_match(
        self, raw: str, expected_merchant: CanonicalMerchant
    ) -> None:
        result = resolve_merchant(raw)
        assert result.merchant == expected_merchant
        assert result.confidence == 1.0
        assert result.resolved_from == "exact"
        assert result.is_resolved is True
        assert result.is_aggregator is False

    @pytest.mark.parametrize(
        ("corporate_alias", "expected_merchant"),
        [
            ("BUNDL TECHNOLOGIES", CanonicalMerchant.SWIGGY),
            ("ANI TECHNOLOGIES", CanonicalMerchant.OLA),
            ("JUBILANT FOODWORKS", CanonicalMerchant.DOMINOS),
            ("HARDCASTLE RESTAURANTS", CanonicalMerchant.MCDONALDS),
            ("DEVYANI INTERNATIONAL", CanonicalMerchant.KFC),
            ("SUPERMARKET GROCERY SUPPLIES", CanonicalMerchant.BIGBASKET),
            ("KIRANAKART", CanonicalMerchant.ZEPTO),
            ("AVENUE SUPERMARTS", CanonicalMerchant.DMART),
            ("AMAZON SELLER SERVICES", CanonicalMerchant.AMAZON),
            ("FLIPKART INTERNET", CanonicalMerchant.FLIPKART),
            ("MYNTRA DESIGNS", CanonicalMerchant.MYNTRA),
            ("RELIANCE RETAIL", CanonicalMerchant.AJIO),
            ("BHARTI AIRTEL", CanonicalMerchant.AIRTEL),
            ("VODAFONE IDEA", CanonicalMerchant.VI),
            ("TATAPOWER", CanonicalMerchant.TATA_POWER),
            ("NOVI DIGITAL", CanonicalMerchant.HOTSTAR),
            ("ONE97 COMMUNICATIONS", CanonicalMerchant.PAYTM),
        ],
    )
    def test_corporate_and_subsidiary_aliases(
        self, corporate_alias: str, expected_merchant: CanonicalMerchant
    ) -> None:
        result = resolve_merchant(corporate_alias)
        assert result.merchant == expected_merchant
        assert result.confidence == 1.0
        assert result.resolved_from == "exact"


class TestPOSNoiseAndNormalization:
    """Tests for rail-specific noise cleaning and POS descriptor resolution."""

    def test_pos_debit_card_with_network_and_token_noise(self) -> None:
        raw = "POS DEBIT VISA AMZN MKTP US*Z34H9K2L0"
        result = resolve_merchant(raw, channel=PaymentChannel.POS)
        assert result.merchant == CanonicalMerchant.AMAZON
        assert result.confidence == 0.7
        assert result.resolved_from == "token"
        assert result.is_aggregator is False

    def test_pos_card_mask_and_city_stripping_leads_to_exact_match(self) -> None:
        raw = "POS 4521XXXXXX1234 SWIGGY BANGALORE"
        result = resolve_merchant(raw, channel=PaymentChannel.POS)
        assert result.merchant == CanonicalMerchant.SWIGGY
        assert result.confidence == 1.0
        assert result.resolved_from == "exact"

    def test_pos_purchase_mastercard_with_city(self) -> None:
        raw = "POS PURCHASE MASTER 5432XXXXXXXX1234 MCDONALDS MUMBAI"
        result = resolve_merchant(raw, channel=PaymentChannel.POS)
        assert result.merchant == CanonicalMerchant.MCDONALDS
        assert result.confidence == 1.0
        assert result.resolved_from == "exact"

    def test_pos_cr_rupay_terminal_noise(self) -> None:
        raw = "POS CR RUPAY 6071XXXXXXXX9999 BIGBASKET"
        result = resolve_merchant(raw, channel=PaymentChannel.POS)
        assert result.merchant == CanonicalMerchant.BIGBASKET
        assert result.confidence == 1.0
        assert result.resolved_from == "exact"

    def test_trailing_delimiter_order_code_noise(self) -> None:
        result = resolve_merchant("SWIGGY*ORDER123")
        assert result.merchant == CanonicalMerchant.SWIGGY
        assert result.confidence == 1.0
        assert result.resolved_from == "exact"

        result2 = resolve_merchant("ZOMATO*ORDER999888")
        assert result2.merchant == CanonicalMerchant.ZOMATO
        assert result2.confidence == 1.0
        assert result2.resolved_from == "exact"

    def test_unicode_normalization_and_spaces(self) -> None:
        result = resolve_merchant("SWIGGY\u00a0INSTAMART\u200b")
        assert result.merchant == CanonicalMerchant.SWIGGY
        assert result.confidence == 1.0


class TestTokenMatching:
    """Tests for Tier 3: multi-word and token matching."""

    def test_space_separated_token_match(self) -> None:
        result = resolve_merchant("SWIGGY ORDER 123")
        assert result.merchant == CanonicalMerchant.SWIGGY
        assert result.confidence == 0.7
        assert result.resolved_from == "token"

    def test_compound_bigram_prioritized_over_single_token(self) -> None:
        # "AMAZON PRIME" should resolve to AMAZON_PRIME rather than AMAZON
        result = resolve_merchant("AMAZON PRIME SUBSCRIPTION")
        assert result.merchant == CanonicalMerchant.AMAZON_PRIME
        assert result.confidence == 0.7
        assert result.resolved_from == "token"

        # "JIO MART" should resolve to JIO_MART rather than JIO
        result_jio = resolve_merchant("JIO MART GROCERY ORDER")
        assert result_jio.merchant == CanonicalMerchant.JIO_MART
        assert result_jio.confidence == 0.7
        assert result_jio.resolved_from == "token"

        # "TATA POWER" should resolve to TATA_POWER
        result_tata = resolve_merchant("TATA POWER BILL PAYMENT")
        assert result_tata.merchant == CanonicalMerchant.TATA_POWER
        assert result_tata.confidence == 0.7
        assert result_tata.resolved_from == "token"


class TestVPAFallbackMatching:
    """Tests for Tier 2: UPI VPA handle fallback matching."""

    def test_garbled_narration_with_clean_vpa(self) -> None:
        result = resolve_merchant("GARBLED NARRATION", vpa="swiggy@okaxis")
        assert result.merchant == CanonicalMerchant.SWIGGY
        assert result.confidence == 0.9
        assert result.resolved_from == "vpa"
        assert result.is_resolved is True

    def test_vpa_with_subtoken_dots(self) -> None:
        result = resolve_merchant("TXN 987654321", vpa="uber.india@icici")
        assert result.merchant == CanonicalMerchant.UBER
        assert result.confidence == 0.9
        assert result.resolved_from == "vpa"

    def test_none_raw_with_valid_vpa(self) -> None:
        result = resolve_merchant(None, vpa="zomato@hdfcbank")
        assert result.merchant == CanonicalMerchant.ZOMATO
        assert result.confidence == 0.9
        assert result.resolved_from == "vpa"

    def test_vpa_without_domain(self) -> None:
        result = resolve_merchant("", vpa="blinkit")
        assert result.merchant == CanonicalMerchant.BLINKIT
        assert result.confidence == 0.9
        assert result.resolved_from == "vpa"


class TestAggregatorDetection:
    """Tests for payment aggregator settlement detection."""

    def test_paytm_qr_vpa_direct(self) -> None:
        result = resolve_merchant("PAYTMQR5FPWQX@PTYS")
        assert result.merchant == CanonicalMerchant.PAYTM
        assert result.is_aggregator is True
        assert result.is_resolved is True

    def test_paytm_qr_in_vpa_fallback(self) -> None:
        result = resolve_merchant("LOCAL TEA STALL", vpa="paytmqr5fpwqx@ptys")
        assert result.merchant == CanonicalMerchant.PAYTM
        assert result.is_aggregator is True
        assert result.resolved_from == "vpa"

    def test_razorpay_settlement(self) -> None:
        result = resolve_merchant("RAZORPAY*MERCHANTSTORE")
        assert result.merchant == CanonicalMerchant.RAZORPAY
        assert result.is_aggregator is True

    def test_billdesk_settlement(self) -> None:
        result = resolve_merchant("BILLDESK PAYMENT GATEWAY")
        assert result.merchant == CanonicalMerchant.BILLDESK
        assert result.is_aggregator is True

    def test_cashfree_settlement(self) -> None:
        result = resolve_merchant("CASHFREE PAYOUTS")
        assert result.merchant == CanonicalMerchant.CASHFREE
        assert result.is_aggregator is True

    def test_instamojo_settlement(self) -> None:
        result = resolve_merchant("INSTAMOJO PAYMENT")
        assert result.merchant == CanonicalMerchant.INSTAMOJO
        assert result.is_aggregator is True

    def test_aggregator_merchants_set_completeness(self) -> None:
        expected = {
            CanonicalMerchant.PAYTM,
            CanonicalMerchant.RAZORPAY,
            CanonicalMerchant.BILLDESK,
            CanonicalMerchant.CASHFREE,
            CanonicalMerchant.INSTAMOJO,
        }
        assert AGGREGATOR_MERCHANTS == expected


class TestUnresolvedP2PAndEdgeCases:
    """Tests for personal transfers and invalid/empty inputs."""

    @pytest.mark.parametrize(
        "p2p_name",
        [
            "RAHUL SHARMA",
            "ANANYA PATEL",
            "MOM",
            "DAD TRANSFER",
            "HOUSE RENT RAJESH",
            "UNKNOWN BENEFICIARY",
        ],
    )
    def test_unresolved_p2p_transfer(self, p2p_name: str) -> None:
        result = resolve_merchant(p2p_name)
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.confidence == 0.0
        assert result.is_resolved is False
        assert result.is_aggregator is False
        assert result.resolved_from == "none"

    def test_none_input(self) -> None:
        result = resolve_merchant(None)
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.confidence == 0.0
        assert result.is_resolved is False
        assert result.resolved_from == "none"

    def test_empty_string(self) -> None:
        result = resolve_merchant("")
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.confidence == 0.0
        assert result.is_resolved is False

    def test_whitespace_only(self) -> None:
        result = resolve_merchant("     ")
        assert result.merchant == CanonicalMerchant.UNKNOWN
        assert result.confidence == 0.0
        assert result.is_resolved is False


class TestCachingAndResolverConfiguration:
    """Tests for LRU cache verification and custom alias dictionary support."""

    def test_lru_cache_hits_on_repeated_resolutions(self) -> None:
        resolver = MerchantResolver()
        resolver.cache_clear()

        # First call: cache miss
        res1 = resolver.resolve("SWIGGY")
        # Second call: cache hit
        res2 = resolver.resolve("SWIGGY")

        assert res1 == res2
        info = resolver.cache_info()
        assert info.hits >= 1

    def test_custom_aliases_override(self) -> None:
        custom_aliases = {
            "MYFAVORITESTORE": CanonicalMerchant.AMAZON,
            "BAKERY": CanonicalMerchant.DOMINOS,
        }
        custom_resolver = MerchantResolver(aliases=custom_aliases)

        # Exact match
        result = custom_resolver.resolve("MYFAVORITESTORE")
        assert result.merchant == CanonicalMerchant.AMAZON
        assert result.confidence == 1.0

        # Aggregator prefix in custom resolver
        result_agg = custom_resolver.resolve("PAYTMQR12345")
        assert result_agg.merchant == CanonicalMerchant.PAYTM
        assert result_agg.is_aggregator is True

        # Token match in custom resolver
        result_token = custom_resolver.resolve("THE BAKERY SHOP")
        assert result_token.merchant == CanonicalMerchant.DOMINOS
        assert result_token.confidence == 0.7

        # VPA match in custom resolver
        result_vpa = custom_resolver.resolve("UNKNOWN", vpa="bakery@bank")
        assert result_vpa.merchant == CanonicalMerchant.DOMINOS
        assert result_vpa.confidence == 0.9

        # VPA subtoken match in custom resolver
        result_vpa_sub = custom_resolver.resolve("UNKNOWN", vpa="corner.bakery@bank")
        assert result_vpa_sub.merchant == CanonicalMerchant.DOMINOS
        assert result_vpa_sub.confidence == 0.9

        # Standard merchant shouldn't match in this strictly isolated custom resolver
        result_std = custom_resolver.resolve("SWIGGY")
        assert result_std.merchant == CanonicalMerchant.UNKNOWN

    def test_token_and_vpa_aggregator_prefix_branches(self) -> None:
        # Token starts with aggregator prefix
        res_token_agg = resolve_merchant("TEA SHOP PAYTMQR998877")
        assert res_token_agg.merchant == CanonicalMerchant.PAYTM
        assert res_token_agg.confidence == 0.7
        assert res_token_agg.is_aggregator is True

        # VPA subtoken starts with aggregator prefix
        res_vpa_sub_agg = resolve_merchant("TXN 123", vpa="store.paytmqr888@icici")
        assert res_vpa_sub_agg.merchant == CanonicalMerchant.PAYTM
        assert res_vpa_sub_agg.confidence == 0.9
        assert res_vpa_sub_agg.is_aggregator is True


class TestImmutabilityAndSchemaValidation:
    """Tests ensuring ResolutionResult is frozen and strictly validated."""

    def test_frozen_immutability(self) -> None:
        result = resolve_merchant("SWIGGY")
        with pytest.raises(ValidationError):
            result.confidence = 0.5

    def test_extra_fields_forbidden(self) -> None:
        with pytest.raises(ValidationError):
            ResolutionResult(
                merchant=CanonicalMerchant.SWIGGY,
                confidence=1.0,
                is_aggregator=False,
                resolved_from="exact",
                unexpected_field="disallowed",  # type: ignore[call-arg]
            )
