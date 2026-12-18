import logging
import random
import uuid
from decimal import Decimal

from account.models import Address
from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import (
    DecimalField,
    ExpressionWrapper,
    F,
    Min,
    OuterRef,
    Prefetch,
    Subquery,
    Sum,
    Value,
)
from django.db.models.functions import Coalesce, NullIf
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.views import APIView
from shipping.models import Shipment

from .models import (
    Cart,
    CartItem,
    Order,
    OrderItem,
    Product,
    ProductSlugHistory,
    ProductCategory,
    ProductImage,
    ProductReview,
    Wishlist,
    WishlistItem,
)
from .r2_storage import (
    generate_presigned_upload_url,
    generate_unique_object_key,
    upload_compressed_image_to_r2,
    validate_image_size,
    validate_image_type,
)
from .serializers import (
    CartItemSerializer,
    CartSerializer,
    CategorySerializer,
    OrderItemSerializer,
    OrderSerializer,
    ProductListSerializer,
    ProductReviewSerializer,
    ReviewPublicSerializer,
    verified_review_ids,
    ReviewSerializer,
    ShopReviewCreateSerializer,
    ProductSerializer,
    WishlistItemSerializer,
    WishlistSerializer,
)

from .cache_utils import (
    CATEGORIES_LIST_CACHE_KEY,
    CATEGORY_GROUPS_LIST_CACHE_KEY,
    cache_get_or_compute,
    apply_catalog_cache_headers,
    cached_catalog_response,
    localized_key,
    product_detail_cache_key,
    products_list_cache_key,
)
from .validators import validate_image_file_extension
from .checkout_security import CheckoutPaymentError

logger = logging.getLogger(__name__)


# Custom throttle for categories - more permissive since it's read-only
class CategoryThrottle(AnonRateThrottle):
    rate = "2000/hour"  # Very permissive for read-only categories


class CategoryUserThrottle(UserRateThrottle):
    rate = "10000/hour"  # Very permissive for authenticated users


# @staff_member_required
# def order_invoice_pdf(request, pk):
#     from weasyprint import HTML

#     order = Order.objects.get_object_or_404(pk)
#     """Generate a PDF invoice for the order."""
#     if not order.invoice:
#         return JsonResponse(
#             {"error": "Invoice not found."}, status=status.HTTP_404_NOT_FOUND
#         )
#     html_string = render_to_string("invoice.html", {"order": order})
#     pdf_file = HTML(string=html_string).write_pdf()
#     response = HttpResponse(pdf_file, content_type="application/pdf")
#     response["Content-Disposition"] = f'inline; filename="invoice_{order.id}.pdf"'
#     return response


PRODUCT_LIST_CACHE_TTL = 300
PRODUCT_DETAIL_CACHE_TTL = 300

_PRODUCT_LIST_IMAGE_PREFETCH = Prefetch(
    "images",
    queryset=ProductImage.objects.order_by("sort_order", "created_at"),
)


# Create your views here.
class ProductList(APIView):
    """GET is public; mutating methods require staff."""

    def get_permissions(self):
        if self.request.method in ("GET", "HEAD", "OPTIONS"):
            return [AllowAny()]
        return [IsAuthenticated(), IsAdminUser()]

    def get(self, request):
        """Retrieve products with filtering, sorting, and pagination."""
        no_cache = request.query_params.get("no_cache") == "1"

        if no_cache:
            return self._build_product_list_response(request)

        cache_key = products_list_cache_key(request.query_params)
        return cached_catalog_response(
            request,
            cache_key,
            PRODUCT_LIST_CACHE_TTL,
            lambda: self._build_product_list_response(request).data,
        )

    def _build_product_list_response(self, request):
        """Build paginated product list payload (DB + serialization)."""
        # Prefetching happens once, right before pagination (see below): collapsing to one
        # card per family builds a fresh queryset that would drop any earlier prefetch.
        #
        # Order type: ``holiday_event=<id>`` lists what that open event can order; without
        # it (or with a closed / unknown event) the listing is a regular order's. Applied
        # first, so category, search, price, sort and card grouping all work within it.
        from api.services.holidays import filter_available_for, open_event_by_id

        order_event = open_event_by_id(request.query_params.get("holiday_event"))
        products = filter_available_for(Product.objects.filter(active=True), order_event)

        # Filtering (categories, optional group shortcut, include subcategories)
        from api.services.category_groups import (
            category_ids_for_group,
            expand_category_ids_for_product_filter,
            storage_filter_for_group,
        )

        from api.services.product_families import (
            parse_storage_param,
            representative_queryset,
        )

        filter_category_ids: list[int] = []
        storage_values = parse_storage_param(request.query_params.get("storage"))

        category_group = request.query_params.get("category_group")
        if category_group and category_group.isdigit():
            group_storage = storage_filter_for_group(int(category_group))
            if group_storage:
                # Storage shortcut group (e.g. "Frozen"): filter by storage, not categories.
                storage_values = storage_values or [group_storage]
            else:
                filter_category_ids.extend(category_ids_for_group(int(category_group)))

        categories = request.query_params.get("categories")
        if categories:
            filter_category_ids.extend(
                int(cid) for cid in categories.split(",") if cid.isdigit()
            )

        category = request.query_params.get("category")
        if category and category.isdigit():
            filter_category_ids.append(int(category))

        if filter_category_ids:
            expanded = expand_category_ids_for_product_filter(filter_category_ids)
            if expanded:
                products = products.filter(categories__id__in=expanded).distinct()
            else:
                products = products.none()

        if storage_values:
            products = products.filter(storage__in=storage_values)

        if request.query_params.get("ships_by_post") == "1":
            products = products.filter(ships_by_post=True)

        # Exclude specific products
        exclude = request.query_params.get("exclude")
        if exclude:
            exclude_ids = [int(pid) for pid in exclude.split(",") if pid.isdigit()]
            if exclude_ids:
                products = products.exclude(id__in=exclude_ids)
                if request.query_params.get("collapse_variants") == "1":
                    # Recommendations: don't offer another version of an excluded dish.
                    from api.services.product_families import family_ids_for

                    products = products.exclude(id__in=family_ids_for(exclude_ids))

        search = request.query_params.get("search")
        search_terms: list[str] = []
        if search:
            from api.services.product_families import search_filter

            # Partial matching so normal typing (prefix/infix) returns results. Every
            # term must hit the product's name, its card's name, its filling or one of
            # its shelves, so "pelmeni" finds "Dumplings stuffed with Beef".
            search_terms = [t.strip() for t in search.split() if t.strip()]
            for term in search_terms:
                products = products.filter(search_filter(term))

        # Annotate with calculated price (base_price + holiday_fee) for filtering and sorting
        products = products.annotate(calculated_price=F("base_price") + F("holiday_fee"))

        price_min = request.query_params.get("price_min")
        price_max = request.query_params.get("price_max")
        if price_min:
            products = products.filter(calculated_price__gte=price_min)
        if price_max:
            products = products.filter(calculated_price__lte=price_max)

        # One card per family and storage (fillings / sizes share a card; ready and frozen
        # get one each). Storefront listings, search and recommendations opt in; carts
        # and wishlists need every product so they don't. The representative is the SKU
        # that matched the filters best.
        # ``collapse_variants=size`` (the shop) collapses only cards whose versions differ
        # by size alone; every other version stays a card of its own.
        collapse_mode = request.query_params.get("collapse_variants")
        collapse = collapse_mode in ("1", "size")
        collapse_cards = None
        if collapse_mode == "size":
            from api.services.product_families import size_only_cards

            collapse_cards = size_only_cards()
        if collapse:
            # Collapsing returns a fresh queryset, so the price annotation is added back
            # for the price sorts below (they used to fail with a 500 on collapsed lists).
            products = representative_queryset(products, collapse_cards).annotate(
                calculated_price=F("base_price") + F("holiday_fee")
            )

        if search_terms:
            from api.services.product_families import search_relevance

            products = products.annotate(search_rank=search_relevance(search_terms))

        # Stock filtering is disabled since Stock model is commented out
        # in_stock = request.query_params.get("in_stock")
        # if in_stock == "1":
        #     products = products.filter(stock__quantity__gt=0)

        # Sorting
        sort = request.query_params.get("sort")
        if sort in ("name_asc", "name_desc"):
            # Alphabetical in the language the customer reads (English when untranslated).
            from localization.content import current_language

            language = current_language()
            if language == "en":
                products = products.annotate(name_sort=F("name"))
            else:
                products = products.annotate(
                    name_sort=Coalesce(NullIf(F(f"name_{language}"), Value("")), F("name"))
                )
            products = products.order_by("name_sort" if sort == "name_asc" else "-name_sort")
        elif sort == "price_asc":
            products = products.order_by("calculated_price")
        elif sort == "price_desc":
            products = products.order_by("-calculated_price")
        elif sort == "created_at_desc":
            products = products.order_by("-created_at")
        elif sort == "created_at_asc":
            products = products.order_by("created_at")
        elif sort in ("sales_desc", "sales_asc"):
            # A card's sales are its family's total, so the order does not depend on
            # which filling happens to be showing.
            products = products.annotate(
                card_sold=Coalesce(F("family__sold_quantity"), F("sold_quantity")),
                card_orders=Coalesce(
                    F("family__sold_orders_count"), F("sold_orders_count")
                ),
            )
            if sort == "sales_desc":
                products = products.order_by("-card_sold", "-card_orders", "id")
            else:
                products = products.order_by("card_sold", "card_orders", "id")
        elif sort == "category_asc":
            # Categories are flat leaves now (no parent tier to sort by first),
            # so sort purely by each product's lowest-alphabetical category name.
            products = (
                products.annotate(
                    category_sort=Coalesce(Min("categories__name"), Value("")),
                )
                .order_by("category_sort", "id")
                .distinct()
            )

        if search_terms:
            # Dishes whose own or card name matches come before ones that only match
            # through a filling or shelf; the chosen sort orders each group.
            chosen = list(products.query.order_by) or list(products.model._meta.ordering)
            products = products.order_by("search_rank", *chosen)

        # Get total count before pagination
        total_count = products.count()

        # Pagination
        limit = int(
            request.query_params.get("limit", 50)
        )  # Default to 50 items per page
        offset = int(
            request.query_params.get("offset", 0)
        )  # Default to start from beginning

        # Apply pagination. Categories and images are loaded for the page in one query
        # each; without this the serializer issues two to three queries per card.
        products = list(
            products.prefetch_related("categories", _PRODUCT_LIST_IMAGE_PREFETCH)[
                offset : offset + limit
            ]
        )

        from api.services.product_families import build_options_map

        serializer = ProductListSerializer(
            products,
            many=True,
            context={
                "options_map": build_options_map(
                    products,
                    event=order_event,
                    same_storage=collapse,
                    cards=collapse_cards,
                )
            },
        )

        # Prepare response data
        response_data = {
            "results": serializer.data,
            "count": total_count,
            "next": (
                f"?limit={limit}&offset={offset + limit}"
                if offset + limit < total_count
                else None
            ),
            "previous": (
                f"?limit={limit}&offset={max(0, offset - limit)}"
                if offset > 0
                else None
            ),
            "limit": limit,
            "offset": offset,
        }

        return Response(response_data)

    def post(self, request):
        """Create a new product with images."""
        serializer = ProductSerializer(data=request.data)
        if serializer.is_valid():
            product = serializer.save()
            return Response(
                ProductSerializer(product).data, status=status.HTTP_201_CREATED
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class ProductDetail(APIView):
    """GET is public; mutating methods require staff."""

    def get_permissions(self):
        if self.request.method in ("GET", "HEAD", "OPTIONS"):
            return [AllowAny()]
        return [IsAuthenticated(), IsAdminUser()]

    @staticmethod
    def _resolve_id(product_ref):
        """Numeric ids stay valid; anything else is a slug (``None`` when unknown)."""
        if str(product_ref).isdigit():
            return int(product_ref)
        found = (
            Product.objects.filter(slug=product_ref).values_list("id", flat=True).first()
        )
        if found is not None:
            return found
        # An address the product had before it was renamed.
        return (
            ProductSlugHistory.objects.filter(slug=product_ref)
            .values_list("product_id", flat=True)
            .first()
        )

    def dispatch(self, request, *args, **kwargs):
        ref = kwargs.pop("product_ref", None)
        if ref is not None:
            product_id = self._resolve_id(ref)
            # An unknown slug has no id; -1 never matches a row, so every method answers 404.
            kwargs["product_id"] = product_id if product_id is not None else -1
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, product_id):
        """Retrieve a single product by id or slug with all images (shared cache + validators)."""
        return cached_catalog_response(
            request,
            product_detail_cache_key(product_id),
            PRODUCT_DETAIL_CACHE_TTL,
            lambda: self._detail_payload(product_id),
        )

    def _detail_payload(self, product_id):
        product = self.get_object(product_id)
        if product is None:
            return None
        return ProductSerializer(product).data

    def put(self, request, product_id):
        """Update a product by replacing it entirely, including images."""
        product = self.get_object(product_id)
        if product:
            serializer = ProductSerializer(product, data=request.data)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"error": gettext("Product not found")}, status=status.HTTP_404_NOT_FOUND
        )

    def patch(self, request, product_id):
        """Partially update a product. If images are included, they replace all existing images."""
        product = self.get_object(product_id)
        if product:
            serializer = ProductSerializer(product, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"error": gettext("Product not found")}, status=status.HTTP_404_NOT_FOUND
        )

    def delete(self, request, product_id):
        """Delete a product and all its images."""
        product = self.get_object(product_id)
        if product:
            # Images are automatically deleted via CASCADE
            product.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        return Response(
            {"error": gettext("Product not found")}, status=status.HTTP_404_NOT_FOUND
        )

    @staticmethod
    def get_object(product_id):
        """Helper method to retrieve a product by ID with images prefetched."""
        try:
            return (
                Product.objects.filter(active=True)
                .select_related("family")
                .prefetch_related("images", "categories")
                .get(id=product_id)
            )
        except Product.DoesNotExist:
            return None


class ProductReviewListCreate(APIView):
    """List approved reviews for a product (GET) or create a product review (POST)."""

    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated()]

    def get_product(self, product_id):
        try:
            return Product.objects.filter(active=True).get(id=product_id)
        except Product.DoesNotExist:
            return None

    def get(self, request, product_id):
        product = self.get_product(product_id)
        if not product:
            return Response(
                {"error": gettext("Product not found")}, status=status.HTTP_404_NOT_FOUND
            )
        # Reviews are shown for the whole card: every filling / size / frozen / ready
        # version of the dish, each labelled with the version that was reviewed.
        from api.services.product_families import family_ids_for

        reviews = (
            ProductReview.objects.filter(
                product_id__in=family_ids_for([product.id]), is_approved=True
            )
            .select_related("user", "product")
            .prefetch_related("images")
        )
        reviews = list(reviews)
        serializer = ReviewPublicSerializer(
            reviews,
            many=True,
            context={"verified_review_ids": verified_review_ids(reviews)},
        )
        return Response(serializer.data)

    def post(self, request, product_id):
        product = self.get_product(product_id)
        if not product:
            return Response(
                {"error": gettext("Product not found")}, status=status.HTTP_404_NOT_FOUND
            )
        # Use ReviewSerializer for input validation (comment is optional for product reviews)
        write_serializer = ReviewSerializer(data=request.data)
        if write_serializer.is_valid():
            review = write_serializer.save(product=product, user=request.user)
            # Respond with the clean public representation
            return Response(
                ReviewPublicSerializer(review).data,
                status=status.HTTP_201_CREATED,
            )
        logger.warning("Review validation failed: %s, data: %s", write_serializer.errors, request.data)
        return Response(write_serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class ShopReviewListCreate(APIView):
    """
    GET  /api/shop-reviews/  — list approved general shop reviews (public).
    POST /api/shop-reviews/  — submit a shop review (auth + must have at least one order).
    """

    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated()]

    def get(self, request):
        reviews = (
            ProductReview.objects.filter(product__isnull=True, is_approved=True)
            .select_related("user")
            .prefetch_related("images")
        )
        serializer = ReviewPublicSerializer(reviews, many=True)
        return Response(serializer.data)

    def post(self, request):
        user = request.user

        if not Order.objects.filter(customer=user).exists():
            return Response(
                {"error": gettext("You need to place at least one order before leaving a shop review.")},
                status=status.HTTP_403_FORBIDDEN,
            )

        if ProductReview.objects.filter(user=user, product__isnull=True).exists():
            return Response(
                {"error": gettext("You have already left a shop review.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        write_serializer = ShopReviewCreateSerializer(data=request.data)
        if write_serializer.is_valid():
            review = write_serializer.save(product=None, user=user)
            return Response(ReviewPublicSerializer(review).data, status=status.HTTP_201_CREATED)

        logger.warning("ShopReview validation failed: %s, data: %s", write_serializer.errors, request.data)
        return Response(write_serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class FeaturedReviewList(APIView):
    """
    GET /api/reviews/featured/ — backward-compatible alias for ReviewHighlightsView.
    Kept so any existing clients do not break; new code should use /api/reviews/highlights/.
    """

    permission_classes = [AllowAny]
    throttle_classes = []

    def get(self, request):
        return ReviewHighlightsView().get(request)


class ReviewHighlightsView(APIView):
    """
    GET /api/reviews/highlights/

    Returns a curated, conversion-friendly mix of approved reviews.

    Ordering rules (per Phase 11 spec):
    1. Featured reviews  — always first, sorted by rating ↓ then recency ↓.
    2. High-rated mix    — remaining slots filled from ≥4★ non-featured reviews.
       - Shop and product reviews are interleaved so both types always appear.
       - Pool is randomly sampled for page freshness on every load.
       - Within the sampled set, sorted by rating ↓ then recency ↓.

    Filters applied to ALL phases:
    - ``is_approved=True``    — never expose unapproved reviews.
    - ``comment != ""``       — never expose reviews without a written comment.

    Product-deleted edge-case: the FK is CASCADE, so deleted products remove the
    review too.  The serializer still guards ``obj.product`` access gracefully.

    Query param: ``limit`` (int, 1–24, default 12).
    """

    permission_classes = [AllowAny]
    throttle_classes = []

    # How many candidates per remaining slot to fetch before sampling
    _POOL_MULTIPLIER = 3

    def get(self, request):
        try:
            limit = max(1, min(24, int(request.query_params.get("limit", 12))))
        except (ValueError, TypeError):
            limit = 12

        qs_base = (
            ProductReview.objects
            .filter(is_approved=True)
            .exclude(comment="")           # never surface reviews with empty comments
            .select_related("user", "product")
            .prefetch_related("images")
        )

        # ── Phase 1: Featured reviews — always first ──────────────────────
        featured = list(
            qs_base.filter(is_featured=True)
            .order_by("-rating", "-created_at")[:limit]
        )
        featured_ids = {r.id for r in featured}
        remaining_slots = limit - len(featured)

        # ── Phase 2: Interleaved shop + product pool ──────────────────────
        sampled: list = []
        if remaining_slots > 0:
            pool_qs = (
                qs_base
                .filter(is_featured=False, rating__gte=4)
                .exclude(id__in=featured_ids)
            )
            fetch_n = remaining_slots * self._POOL_MULTIPLIER

            # Fetch each type separately so interleaving is guaranteed
            shop_candidates = list(
                pool_qs.filter(product__isnull=True)
                .order_by("-rating", "-created_at")[:fetch_n]
            )
            product_candidates = list(
                pool_qs.filter(product__isnull=False)
                .order_by("-rating", "-created_at")[:fetch_n]
            )

            # Interleave shop / product so both types are represented
            interleaved: list = []
            si = pi = 0
            while len(interleaved) < fetch_n:
                advanced = False
                if si < len(shop_candidates):
                    interleaved.append(shop_candidates[si]); si += 1; advanced = True
                if pi < len(product_candidates):
                    interleaved.append(product_candidates[pi]); pi += 1; advanced = True
                if not advanced:
                    break

            # Random sample for freshness; then sort sampled set by quality
            sampled = random.sample(interleaved, min(remaining_slots, len(interleaved)))
            sampled.sort(key=lambda r: (-r.rating, -r.created_at.timestamp()))

        # ── Final list: featured block first, curated mix after ───────────
        combined = featured + sampled

        serializer = ReviewPublicSerializer(
            combined,
            many=True,
            context={"verified_review_ids": verified_review_ids(combined)},
        )
        return Response(serializer.data)


class ShopReviewView(APIView):
    """
    GET  /api/reviews/shop/  — list all approved general shop reviews (public).
    POST /api/reviews/shop/  — submit a shop review.

    POST rules:
    - User must be authenticated.
    - User must have at least one order.
    - One shop review per user (duplicate is rejected with a friendly message).
    - ``product`` is always forced to ``None`` — clients cannot override this.
    - ``comment`` is required (validated by ShopReviewCreateSerializer).
    - ``rating`` is required.

    Serializer split:
    - Input  → ShopReviewCreateSerializer  (only rating / title / comment)
    - Output → ReviewPublicSerializer      (full public-safe representation)
    """

    def get_permissions(self):
        if self.request.method == "GET":
            return [AllowAny()]
        return [IsAuthenticated()]

    def get(self, request):
        reviews = (
            ProductReview.objects.filter(product__isnull=True, is_approved=True)
            .select_related("user")
            .prefetch_related("images")
            .order_by("-created_at")
        )
        serializer = ReviewPublicSerializer(reviews, many=True)
        return Response(serializer.data)

    def post(self, request):
        user = request.user

        if not Order.objects.filter(customer=user).exists():
            return Response(
                {"error": gettext("You need to place at least one order before leaving a shop review.")},
                status=status.HTTP_403_FORBIDDEN,
            )

        if ProductReview.objects.filter(user=user, product__isnull=True).exists():
            return Response(
                {"error": gettext("You have already left a shop review.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        write_serializer = ShopReviewCreateSerializer(data=request.data)
        if write_serializer.is_valid():
            review = write_serializer.save(product=None, user=user)
            return Response(
                ReviewPublicSerializer(review).data,
                status=status.HTTP_201_CREATED,
            )

        logger.warning("ShopReview validation failed: %s, data: %s", write_serializer.errors, request.data)
        return Response(write_serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class ShopReviewMeView(APIView):
    """
    GET /api/reviews/shop/me/

    Returns the authenticated user's shop-review eligibility status and, if they
    have already reviewed, their existing review object.

    Response shape:
    {
        "can_review": bool,
        "has_order": bool,
        "has_existing_review": bool,
        "review": <review object or null>
    }
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user

        has_order = Order.objects.filter(customer=user).exists()
        existing = (
            ProductReview.objects.filter(user=user, product__isnull=True)
            .select_related("user")
            .prefetch_related("images")
            .first()
        )
        has_existing = existing is not None
        can_review = has_order and not has_existing

        review_data = None
        if existing:
            review_data = {
                "id": existing.id,
                "rating": existing.rating,
                "title": existing.title,
                "comment": existing.comment,
                "created_at": existing.created_at,
                "images": [
                    {
                        "id": img.id,
                        "image_url": img.image_url,
                        "sort_order": img.sort_order,
                        "alt_text": img.alt_text,
                    }
                    for img in existing.images.all()
                ],
            }

        return Response(
            {
                "can_review": can_review,
                "has_order": has_order,
                "has_existing_review": has_existing,
                "review": review_data,
            }
        )


class CategoryList(APIView):
    permission_classes = [AllowAny]  # Allow unauthenticated access to view categories
    throttle_classes = []  # Disable throttling for categories endpoint

    def get(self, request):
        """Retrieve all categories."""
        # v7: prefer category image_url, else top-seller product image.
        response_data = cache_get_or_compute(
            localized_key(CATEGORIES_LIST_CACHE_KEY),
            3600,
            lambda: self._build_category_list_data(),
        )
        return apply_catalog_cache_headers(Response(response_data))

    def _build_category_list_data(self):
        categories = list(ProductCategory.objects.all())
        category_ids = [c.id for c in categories]

        from api.services.category_display import category_display_context

        serializer = CategorySerializer(
            categories,
            many=True,
            context=category_display_context(category_ids),
        )
        return serializer.data


class HolidayEventList(APIView):
    """Holidays customers can order for right now (drives the picker and site theme)."""

    permission_classes = [AllowAny]
    throttle_classes = []

    def get(self, request):
        from api.services.holidays import open_holiday_events_payload

        return Response(open_holiday_events_payload())


class CategoryGroupList(APIView):
    """All category groups for storefront navigation."""

    permission_classes = [AllowAny]
    throttle_classes = []

    def get(self, request):
        response_data = cache_get_or_compute(
            localized_key(CATEGORY_GROUPS_LIST_CACHE_KEY),
            3600,
            self._build_category_group_list_data,
        )
        return apply_catalog_cache_headers(Response(response_data))

    @staticmethod
    def _build_category_group_list_data():
        from api.models import CategoryGroup
        from api.serializers import CategoryGroupSerializer
        from api.services.category_display import (
            products_count_by_category_id,
            top_post_product_image,
        )

        groups = list(
            CategoryGroup.objects.prefetch_related("categories").order_by("-name")
        )
        all_cat_ids: list[int] = []
        for group in groups:
            all_cat_ids.extend(c.id for c in group.categories.all())
        products_count = products_count_by_category_id(list(set(all_cat_ids)))

        from api.models import Product

        from api.services.product_families import shop_card_key, size_only_cards

        # Cards as the shop shows them: each product, sizes of a size-only dish once.
        size_cards = size_only_cards()
        storage_cards: dict[str, set] = {}
        post_cards: set = set()
        for storage, product_id, family_id, ships_by_post in Product.objects.filter(
            active=True, available_for__in=Product.REGULAR_ORDER_AVAILABILITY
        ).values_list("storage", "id", "family_id", "ships_by_post"):
            card = shop_card_key(product_id, family_id, storage, size_cards)
            storage_cards.setdefault(storage, set()).add(card)
            if ships_by_post:
                post_cards.add(card)
        storage_counts = {k: len(v) for k, v in storage_cards.items()}

        data = []
        for group in groups:
            if group.storage_filter:
                count = storage_counts.get(group.storage_filter, 0)
            elif group.ships_by_post:
                count = len(post_cards)
            else:
                count = sum(
                    products_count.get(c.id, 0) for c in group.categories.all()
                )
            row = CategoryGroupSerializer(
                group,
                context={"products_count": {group.id: count}},
            ).data
            if group.ships_by_post and not row.get("image_url"):
                row = dict(row)
                row["image_url"] = top_post_product_image()
            data.append(row)

        return data


# class StockUpdateView(APIView):
#     def patch(self, request, product_id):
#         """Update stock for a specific product."""
#         try:
#             stock = Stock.objects.get(product_id=product_id)
#             stock.quantity += int(request.data.get("quantity", 0))
#             stock.save()
#             return Response(
#                 {"message": "Stock updated successfully."}, status=status.HTTP_200_OK
#             )
#         except Stock.DoesNotExist:
#             return Response(
#                 {"error": "Product not found."}, status=status.HTTP_404_NOT_FOUND
#             )
# except Exception as e:
#     return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


# class OrderListCreateView(APIView):
#     """List all orders or create a new order."""

#     permission_classes = [IsAuthenticated]

#     def get(self, request):
#         """Retrieve all orders for the authenticated user."""
#         orders = Order.objects.filter(customer=request.user).order_by("-id")
#         serializer = OrderSerializer(orders, many=True)
#         return Response(serializer.data)

#     def post(self, request):
#         """Create a new order."""
#         # Add customer from authenticated user
#         data = request.data.copy()
#         data["customer"] = request.user.id

#         serializer = OrderSerializer(data=data)
#         if serializer.is_valid():
#             try:
#                 # Create the order
#                 order = serializer.save()
#                 return Response(
#                     OrderSerializer(order).data, status=status.HTTP_201_CREATED
#                 )
#             except Exception as e:
#                 return Response(
#                     {"error": f"Failed to create order: {str(e)}"},
#                     status=status.HTTP_400_BAD_REQUEST,
#                 )
#         return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


def _annotate_total_for_sort(orders):
    """Annotate an Order queryset with ``_total_sort`` matching Order.total_price.

    ``Order.total_price`` is a Python @property, so it cannot appear directly in
    ``.order_by()``. We replicate it at the DB level so price-based sorting works
    for the customer order list views.
    """
    from decimal import Decimal

    decimal_field = DecimalField(max_digits=14, decimal_places=2)

    # Per-item line total preferring the snapshot ``item_price``, falling back to
    # the current ``product.price`` for legacy rows.
    line_total = ExpressionWrapper(
        Coalesce(F("item_price"), F("product__price")) * F("quantity"),
        output_field=decimal_field,
    )

    items_total_subquery = (
        OrderItem.objects.filter(order=OuterRef("pk"))
        .annotate(_line=line_total)
        .values("order")
        .annotate(_sum=Sum("_line"))
        .values("_sum")
    )

    zero = Decimal("0.00")
    hundred = Decimal("100")

    return orders.annotate(
        _items_total=Coalesce(
            Subquery(items_total_subquery, output_field=decimal_field),
            zero,
            output_field=decimal_field,
        ),
    ).annotate(
        _total_sort=ExpressionWrapper(
            F("_items_total")
            + (F("_items_total") * F("holiday_fee") / hundred)
            + F("delivery_fee")
            - F("discount"),
            output_field=decimal_field,
        ),
    )


class OrderListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get user's orders with filtering and pagination."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Get user's orders
        orders = (
            Order.objects.filter(customer=request.user)
            .select_related("holiday_event")
            .prefetch_related("items__product")
        )

        # Filtering
        status_filter = request.query_params.get("status")
        if status_filter:
            orders = orders.filter(status=status_filter)

        # Date filtering
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")
        if date_from:
            orders = orders.filter(created_at__date__gte=date_from)
        if date_to:
            orders = orders.filter(created_at__date__lte=date_to)

        # Sorting
        sort = request.query_params.get("sort", "-created_at")
        if sort in [
            "created_at",
            "-created_at",
            "order_date",
            "-order_date",
            "delivery_date",
            "-delivery_date",
            "total_price",
            "-total_price",
        ]:
            # Map order_date to created_at for backward compatibility
            if sort == "order_date":
                sort = "created_at"
            elif sort == "-order_date":
                sort = "-created_at"
            # total_price is a Python @property, not a DB column.
            # Annotate the queryset with a DB-level computed total that mirrors
            # Order.total_price = sum(line_total) * (1 + holiday_fee/100)
            #                    + delivery_fee - discount
            if sort in ("total_price", "-total_price"):
                orders = _annotate_total_for_sort(orders)
                sort = "_total_sort" if sort == "total_price" else "-_total_sort"
            orders = orders.order_by(sort)

        # Pagination
        limit = int(request.query_params.get("limit", 20))
        offset = int(request.query_params.get("offset", 0))

        total_count = orders.count()
        orders = orders[offset : offset + limit]

        serializer = OrderSerializer(orders, many=True)

        response_data = {
            "results": serializer.data,
            "count": total_count,
            "next": (
                f"?limit={limit}&offset={offset + limit}"
                if offset + limit < total_count
                else None
            ),
            "previous": (
                f"?limit={limit}&offset={max(0, offset - limit)}"
                if offset > 0
                else None
            ),
            "limit": limit,
            "offset": offset,
        }

        return Response(response_data)

    def post(self, request):
        """Create a new order from cart items."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            with transaction.atomic():
                return self._create_order_from_cart(request)
        except Cart.DoesNotExist:
            return Response(
                {"error": gettext("Cart not found")}, status=status.HTTP_404_NOT_FOUND
            )
        except CheckoutPaymentError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except ValidationError as e:
            # Model validation: its messages are written for customers (and translated).
            return Response({"error": " ".join(e.messages)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            # Anything else is a fault on our side: the details go to the log, not to the
            # customer (exception text is English and may describe internals).
            logger.exception("Error creating order for user %s", request.user.pk)
            return Response(
                {"error": gettext("We could not create your order. Please try again or contact us.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

    def _create_order_from_cart(self, request):
        """Create order, items, and shipment inside an atomic transaction."""
        from notifications.services.order_alerts import (
            schedule_new_frontend_order_telegram_alert,
        )

        # Lock cart so concurrent checkout requests cannot read the same lines twice.
        cart = Cart.objects.select_for_update().get(user=request.user)
        # A switched-off product is never sold; the customer reviews the new total first.
        if CartView.drop_inactive_lines(cart):
            return Response(Cart.ITEMS_REMOVED_ERROR, status=status.HTTP_409_CONFLICT)
        cart_items = list(
            cart.items.select_related("product").prefetch_related(
                "product__categories"
            ).all()
        )

        if not cart_items:
            return Response(
                {"error": gettext("Cart is empty")}, status=status.HTTP_400_BAD_REQUEST
            )

        from account.order_names import require_customer_names
        from account.order_phone import require_customer_phone

        names_error = require_customer_names(
            request.user,
            request.data.get("first_name"),
            request.data.get("surname"),
        )
        if names_error is not None:
            return names_error

        phone_error = require_customer_phone(
            request.user, request.data.get("phone")
        )
        if phone_error is not None:
            return phone_error

        # Reject client-controlled payment_status (paid must come from Stripe verify).
        if "payment_status" in request.data:
            from api.checkout_security import payment_status_rejection_response

            return payment_status_rejection_response()

        from api.checkout_security import (
            discount_for_coupon,
            normalize_coupon_code,
            resolve_post_delivery_fee,
            verify_stripe_payment_for_checkout,
        )

        # Discount: server-side coupon only (never trust request/cart monetary discount).
        coupon_code = normalize_coupon_code(
            request.data.get("coupon_code")
            or getattr(cart, "coupon_code", None)
        )
        # If FE only persisted discount via prior coupon apply, re-derive from save10
        # when cart.discount > 0 and coupon_code omitted (compat): treat as save10.
        if not coupon_code and cart.discount and Decimal(str(cart.discount)) > 0:
            coupon_code = "save10"
        discount_value = discount_for_coupon(
            Decimal(str(cart.sum_price or 0)), coupon_code
        )

        # Automatic promotions (Jerky 5+1): computed server-side from the locked cart
        # lines and frozen onto the order. Stacks with the coupon, which keeps its
        # own basis (cart.sum_price), so the two discounts never interfere.
        from api.services.promotions import compute_promo

        promo = compute_promo(cart_items)

        shipping_method_id = request.data.get("shipping_method_id")
        address_data = request.data.get("address") or {}
        if not isinstance(address_data, dict):
            address_data = {}

        # Delivery address is required and fully validated when placing an order.
        from account.address_validation import validate_street_address

        delivery_errors = validate_street_address(
            address_line=address_data.get("address_line"),
            address_line2=address_data.get("address_line2"),
            city=address_data.get("city"),
            postal_code=address_data.get("postal_code"),
            require_line2=False,
            require_complete=True,
        )
        if delivery_errors:
            return Response(
                {
                    "error": gettext("Please fix delivery address fields."),
                    "errors": delivery_errors,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Delivery fee: home delivery recalculated server-side; post uses Sendcloud re-quote.
        delivery_fee_value = Decimal("0.00")
        if cart.is_home_delivery:
            delivery_fee_value = Decimal("0.00")  # filled after order via calculator
        elif shipping_method_id:
            try:
                quote_address = {
                    "country": address_data.get("country") or "GB",
                    "postal_code": address_data.get("postal_code") or "",
                    "city": address_data.get("city") or "",
                    "address_line": address_data.get("address_line") or "",
                    "address_line2": address_data.get("address_line2") or "",
                }
                delivery_fee_value = resolve_post_delivery_fee(
                    shipping_method_id=int(shipping_method_id),
                    address=quote_address,
                    cart_items=cart_items,
                )
            except (TypeError, ValueError) as exc:
                return Response(
                    {"error": str(exc) or "Invalid shipping method"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            except Exception as exc:
                logger.exception("Shipping re-quote failed: %s", exc)
                return Response(
                    {"error": gettext("Unable to verify shipping price. Please try again.")},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
        else:
            return Response(
                {
                    "error": (
                        "shipping_method_id is required for post delivery orders"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Holiday occasion (Christmas / New Year): re-check at checkout — the admin may
        # have switched the event off, or the cart may have become a parcel order.
        holiday_event = cart.holiday_event
        if holiday_event is not None:
            from api.services.holidays import UNAVAILABLE_CODE, holiday_choice_error

            holiday_error = holiday_choice_error(holiday_event, cart)
            if holiday_error:
                return Response(
                    {"error": holiday_error, "code": UNAVAILABLE_CODE},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Order type vs products: the server decides, whatever the browser showed. A
        # product can have been restricted after it went into the basket.
        from api.services.holidays import order_type_error_body, unavailable_cart_items

        unavailable = unavailable_cart_items(cart_items, holiday_event)
        if unavailable:
            return Response(
                order_type_error_body(unavailable, holiday_event),
                status=status.HTTP_400_BAD_REQUEST,
            )

        order_data = {
            "customer": request.user,
            "holiday_event": holiday_event,
            "holiday_fee": (
                holiday_event.surcharge_percent if holiday_event else Decimal("0")
            ),
            "notes": cart.notes or request.data.get("notes", ""),
            "delivery_date": cart.delivery_date
            or request.data.get("delivery_date"),
            "discount": discount_value,
            "promo_discount": promo.discount,
            "is_home_delivery": cart.is_home_delivery,
            "delivery_fee": delivery_fee_value,
            "status": "pending",
            "source": Order.Source.FRONTEND,
        }

        shipping_details_data = {}
        if shipping_method_id and not cart.is_home_delivery:
            shipping_details_data["shipping_method_id"] = int(shipping_method_id)

        # Optional Stripe: verify PI server-side; never trust client payment_status.
        payment_intent_id = request.data.get("payment_intent_id")
        if payment_intent_id:
            order_data["payment_intent_id"] = payment_intent_id

        # Keep order address live: update the customer profile from checkout,
        # leave order.address / order.billing_address empty until a freeze status.
        from account.models import Profile

        profile, _ = Profile.objects.get_or_create(user=request.user)
        if profile.address_id:
            address = profile.address
        else:
            address = Address()
        address.address_line = (address_data.get("address_line") or "").strip()
        address.address_line2 = (address_data.get("address_line2") or "").strip()
        address.city = (address_data.get("city") or "").strip()
        address.postal_code = (address_data.get("postal_code") or "").strip()
        address.save()
        if profile.address_id != address.pk:
            profile.address = address
            profile.save(update_fields=["address"])
        order_data["address"] = None

        # Billing address: when use-delivery is checked, leave order billing empty.
        bill_use_delivery = request.data.get("bill_use_delivery_address")
        if bill_use_delivery is None:
            billing_payload = request.data.get("billing_address") or {}
            if isinstance(billing_payload, dict) and (
                "bill_use_delivery_address" in billing_payload
            ):
                bill_use_delivery = billing_payload.get("bill_use_delivery_address")
        if bill_use_delivery is None:
            bill_use_delivery = True
        order_data["bill_use_delivery_address"] = bool(bill_use_delivery)

        from account.billing_address import (
            billing_payload_from_request,
            upsert_profile_billing_address,
            validate_billing_street,
        )

        if order_data["bill_use_delivery_address"]:
            order_data["billing_address"] = None
            profile.bill_use_delivery_address = True
            profile.save(update_fields=["bill_use_delivery_address"])
        else:
            billing_fields = billing_payload_from_request(request.data)
            street_errors = validate_billing_street(
                billing_fields, require_complete=True
            )
            if street_errors:
                return Response(
                    {
                        "error": gettext("Please fix billing address fields."),
                        "errors": street_errors,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            profile.bill_use_delivery_address = False
            upsert_profile_billing_address(profile, billing_fields)
            profile.save(update_fields=["bill_use_delivery_address", "billing_address"])
            order_data["billing_address"] = None

        order = Order.objects.create(**order_data)
        if shipping_details_data:
            Shipment.objects.create(
                order=order,
                status=Shipment.Status.DRAFT,
                **shipping_details_data,
            )

        # Create order items from cart items, attributing promo free units per line.
        for cart_item in cart_items:
            OrderItem.objects.create(
                order=order,
                product=cart_item.product,
                quantity=cart_item.quantity,
                free_quantity=promo.free_quantity_for_product(cart_item.product_id),
            )

        # Home delivery: compute fee from cart weight/rules (never client-supplied).
        if order.is_home_delivery and not order.delivery_fee_manual:
            self._calculate_delivery_type_and_fee(order)
            order.refresh_from_db()

        # Verify payment against final order total (includes server delivery fee).
        if payment_intent_id:
            ok, pay_error = verify_stripe_payment_for_checkout(
                payment_intent_id=str(payment_intent_id),
                user=request.user,
                expected_total=order.total_price,
            )
            if not ok:
                # Roll back by raising — we are inside transaction.atomic()
                raise CheckoutPaymentError(pay_error or gettext("Payment verification failed"))
            from api.services.product_sales import set_order_status

            set_order_status(order, "paid", payment_status="succeeded")
            order.refresh_from_db()

        # Trigger shipment creation if order is paid and has shipping method
        shipping_details = getattr(order, "shipping_details", None)
        if (
            order.status == "paid"
            and shipping_details
            and shipping_details.shipping_method_id
            and order.is_home_delivery
        ):
            # Import here to avoid circular imports
            from shipping.sendcloud_shipping import ShippingService

            try:
                shipping_service = ShippingService()
                result = shipping_service.create_shipment_for_order(order)

                if result.get("skipped"):
                    pass
                elif result.get("success"):
                    logger.info(
                        f"Shipment created for order {order.id}: "
                        f"tracking={result.get('tracking_number')}"
                    )
                else:
                    logger.warning(
                        f"Failed to create shipment for order {order.id}: "
                        f"{result.get('error')}"
                    )
            except Exception as e:
                # Don't fail the order creation if shipment creation fails
                logger.error(
                    f"Exception while creating shipment for order {order.id}: {e}",
                    exc_info=True,
                )

        # Do not auto-promote paid → ready_to_ship.
        # If ops sets status to ready_to_ship manually, shipment automation
        # remains automatic via shipping signals on that transition.

        # Delete the cart instance completely after order is created
        # This ensures all cart data is transferred to the order
        cart.delete()

        schedule_new_frontend_order_telegram_alert(order.id)

        serializer = OrderSerializer(order)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def _calculate_delivery_type_and_fee(self, order):
        """
        Calculate delivery type and fee automatically based on cart contents.
        Uses Royal Mail pricing for post-delivery group categories (same as cart).
        """
        from decimal import Decimal

        from api.services.post_delivery_categories import (
            product_has_post_delivery_category,
        )
        from shipping.sendcloud_shipping import ShippingService

        items = order.items.select_related("product").all()

        if not order.delivery_fee_manual:
            all_post_delivery = all(
                item.product and product_has_post_delivery_category(item.product)
                for item in items
            ) and items.exists()

            if all_post_delivery:
                # All lines are in the post-delivery category group — Royal Mail pricing
                order.is_home_delivery = False
                total_weight = ShippingService.parcel_weight_kg_from_line_items(
                    items
                )
                addr = order.get_delivery_address()
                postal = (addr.postal_code or "").strip() if addr else ""
                order.delivery_fee = ShippingService.get_delivery_fee_by_weight(
                    total_weight,
                    to_country="GB",
                    to_postal_code=postal or None,
                )
            else:
                order.is_home_delivery = True
                merch = Decimal(0)
                for item in items:
                    tp = item.get_total_price()
                    if tp != "":
                        merch += Decimal(str(tp))
                order.delivery_fee = (
                    Decimal("0") if merch >= Decimal("200") else Decimal("10")
                )
        order.save()


class OrderDetailView(APIView):
    """
    Retrieve, update or delete a specific order.
    """

    permission_classes = [IsAuthenticated]

    def get_object(self, order_id, user):
        """Get order object and check ownership."""
        try:
            return (
                Order.objects.select_related(
                    "address", "shipping_details", "holiday_event"
                )
                .get(id=order_id, customer=user)
            )
        except Order.DoesNotExist:
            return None

    def get(self, request, order_id):
        """Retrieve a specific order."""
        order = self.get_object(order_id, request.user)
        if order:
            serializer = OrderSerializer(order)
            return Response(serializer.data)
        return Response({"error": gettext("Order not found")}, status=status.HTTP_404_NOT_FOUND)

    @transaction.atomic
    def put(self, request, order_id):
        """Update an order entirely."""
        order = self.get_object(order_id, request.user)
        if order:
            serializer = OrderSerializer(order, data=request.data)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response({"error": gettext("Order not found")}, status=status.HTTP_404_NOT_FOUND)

    @transaction.atomic
    def patch(self, request, order_id):
        """Update order status (limited to certain statuses for customers)."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        order = self.get_object(order_id, request.user)
        if order:
            serializer = OrderSerializer(order, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        return Response({"error": gettext("Order not found")}, status=status.HTTP_404_NOT_FOUND)

    def delete(self, request, order_id):
        """Delete an order."""
        order = self.get_object(order_id, request.user)
        if order:
            order.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        return Response({"error": gettext("Order not found")}, status=status.HTTP_404_NOT_FOUND)


class OrderItemView(APIView):
    """Manage order items."""

    permission_classes = [IsAuthenticated]

    def post(self, request, order_id):
        """Add an item to an order."""
        try:
            order = Order.objects.select_for_update().get(
                id=order_id, customer=request.user
            )
        except Order.DoesNotExist:
            return Response(
                {"error": gettext("Order not found")}, status=status.HTTP_404_NOT_FOUND
            )

        product_id = request.data.get("product")
        quantity = request.data.get("quantity", 1)

        # Validate product exists
        try:
            product = Product.objects.filter(active=True).get(id=product_id)
        except Product.DoesNotExist:
            return Response(
                {"error": gettext("Product not found")}, status=status.HTTP_404_NOT_FOUND
            )

        # Validate quantity
        if quantity <= 0:
            return Response(
                {"error": gettext("Quantity must be greater than 0")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Add item to order (raises ValidationError if item already exists)
        try:
            item = order.add_item_safely(product, quantity)
            serializer = OrderItemSerializer(item)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        except ValidationError as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @transaction.atomic
    def delete(self, request, order_id, item_id):
        """Remove an item from an order."""
        try:
            order = Order.objects.get(id=order_id, customer=request.user)
            item = OrderItem.objects.get(id=item_id, order=order)
            item.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except (Order.DoesNotExist, OrderItem.DoesNotExist):
            return Response(
                {"error": gettext("Order or item not found")}, status=status.HTTP_404_NOT_FOUND
            )


class WishlistView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get user's wishlist."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Get or create wishlist for user
        wishlist, created = Wishlist.objects.get_or_create(user=request.user)
        serializer = WishlistSerializer(wishlist)
        return Response(serializer.data)

    def post(self, request):
        """Add a product to wishlist."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Support both product_id and productId for frontend compatibility
        product_id = request.data.get("product_id") or request.data.get("productId")
        if not product_id:
            return Response(
                {"error": gettext("product_id is required")}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            product = Product.objects.filter(active=True).get(id=product_id)
        except Product.DoesNotExist:
            return Response(
                {"error": gettext("Product not found")}, status=status.HTTP_404_NOT_FOUND
            )

        # Get or create wishlist for user
        wishlist, created = Wishlist.objects.get_or_create(user=request.user)

        # Check if already in wishlist
        wishlist_item, created = WishlistItem.objects.get_or_create(
            wishlist=wishlist, product=product
        )

        if created:
            serializer = WishlistItemSerializer(wishlist_item)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        else:
            return Response(
                {"message": gettext("Product already in wishlist")}, status=status.HTTP_200_OK
            )

    def delete(self, request):
        """Remove a product from wishlist."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Support both product_id and productId for frontend compatibility
        product_id = request.data.get("product_id") or request.data.get("productId")
        if not product_id:
            return Response(
                {"error": gettext("product_id is required")}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            wishlist = Wishlist.objects.get(user=request.user)
            wishlist_item = WishlistItem.objects.get(
                wishlist=wishlist, product_id=product_id
            )
            wishlist_item.delete()
            return Response(
                {"message": gettext("Product removed from wishlist")}, status=status.HTTP_200_OK
            )
        except Wishlist.DoesNotExist:
            return Response(
                {"error": gettext("Wishlist not found")}, status=status.HTTP_404_NOT_FOUND
            )
        except WishlistItem.DoesNotExist:
            return Response(
                {"error": gettext("Product not in wishlist")}, status=status.HTTP_404_NOT_FOUND
            )


class CartView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get user's cart with all items."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Get or create cart for user
        cart, created = Cart.objects.get_or_create(user=request.user)
        removed_inactive = cart.drop_inactive_items()
        if removed_inactive or cart.items.exists():
            self._calculate_delivery_type_and_fee(cart)
            cart.save(
                update_fields=[
                    "is_home_delivery",
                    "delivery_fee",
                    "holiday_event",
                    "updated_at",
                ]
            )
        serializer = CartSerializer(cart)
        return Response(serializer.data)

    def post(self, request):
        """Add a product to cart or update quantity."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Support both product_id and productId for frontend compatibility
        product_id = request.data.get("product_id") or request.data.get("productId")
        quantity = request.data.get("quantity", 1)

        if not product_id:
            return Response(
                {"error": gettext("product_id is required")}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            from decimal import Decimal

            quantity = Decimal(str(quantity))
            if quantity <= 0:
                return Response(
                    {"error": gettext("Quantity must be greater than 0")},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        except (ValueError, TypeError, Exception):
            return Response(
                {"error": gettext("Invalid quantity")}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            product = Product.objects.filter(active=True).get(id=product_id)
        except Product.DoesNotExist:
            return Response(
                {"error": gettext("Product not found")}, status=status.HTTP_404_NOT_FOUND
            )

        # Get or create cart for user
        cart, created = Cart.objects.get_or_create(user=request.user)
        self.drop_inactive_lines(cart)

        # When syncing a merged cart, frontend sends replace=true to SET quantity
        # instead of adding (POST would otherwise double quantities on races/retries).
        replace_quantity = request.data.get("replace") in (
            True,
            "true",
            "1",
            1,
        )

        # The basket's order type (regular / Christmas / New Year) decides which products
        # may be added. A line already in the basket can still be reduced.
        from api.services.holidays import product_available_for, single_product_error_body

        if not product_available_for(product, cart.holiday_event):
            current = CartItem.objects.filter(cart=cart, product=product).first()
            reduces = (
                replace_quantity and current is not None and quantity <= current.quantity
            )
            if not reduces:
                return Response(
                    single_product_error_body(product, cart.holiday_event),
                    status=status.HTTP_400_BAD_REQUEST,
                )

        cart_item, item_created = CartItem.objects.get_or_create(
            cart=cart, product=product, defaults={"quantity": quantity}
        )

        if not item_created:
            if replace_quantity:
                cart_item.quantity = quantity
            else:
                cart_item.quantity += quantity
            cart_item.save()

        # Recalculate delivery fee based on updated cart contents
        self._calculate_delivery_type_and_fee(cart)
        cart.save()

        serializer = CartItemSerializer(cart_item)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def patch(self, request):
        """Update cart item quantity."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Support both product_id and productId for frontend compatibility
        product_id = request.data.get("product_id") or request.data.get("productId")
        quantity = request.data.get("quantity")

        if not product_id or quantity is None:
            return Response(
                {"error": gettext("product_id and quantity are required")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            from decimal import Decimal

            quantity = Decimal(str(quantity))
            if quantity < 0:
                return Response(
                    {"error": gettext("Quantity cannot be negative")},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        except (ValueError, TypeError, Exception):
            return Response(
                {"error": gettext("Invalid quantity")}, status=status.HTTP_400_BAD_REQUEST
            )

        try:
            cart = Cart.objects.get(user=request.user)
            cart_item = CartItem.objects.get(cart=cart, product_id=product_id)

            if quantity == 0:
                # Remove item if quantity is 0
                cart_item.delete()

                # Recalculate delivery fee after removing item
                self._calculate_delivery_type_and_fee(cart)
                cart.save()

                return Response(
                    {"message": gettext("Item removed from cart")}, status=status.HTTP_200_OK
                )
            else:
                # A line that is no longer available for the order type can be reduced,
                # not increased.
                from api.services.holidays import (
                    product_available_for,
                    single_product_error_body,
                )

                if quantity > cart_item.quantity and not product_available_for(
                    cart_item.product, cart.holiday_event
                ):
                    return Response(
                        single_product_error_body(cart_item.product, cart.holiday_event),
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                # Update quantity
                cart_item.quantity = quantity
                cart_item.save()

                # Recalculate delivery fee based on updated cart contents
                self._calculate_delivery_type_and_fee(cart)
                cart.save()

                serializer = CartItemSerializer(cart_item)
                return Response(serializer.data)

        except Cart.DoesNotExist:
            return Response(
                {"error": gettext("Cart not found")}, status=status.HTTP_404_NOT_FOUND
            )
        except CartItem.DoesNotExist:
            return Response(
                {"error": gettext("Item not in cart")}, status=status.HTTP_404_NOT_FOUND
            )

    @transaction.atomic
    def put(self, request):
        """Update cart metadata (notes, delivery prefs). Pricing is server-controlled."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            cart = Cart.objects.get(user=request.user)
            # Before the order-type check: a hidden "sent by post" line must not keep the
            # basket a parcel.
            self.drop_inactive_lines(cart)

            # Reject client-supplied monetary pricing fields
            if "discount" in request.data or "delivery_fee" in request.data:
                return Response(
                    {
                        "error": (
                            "discount and delivery_fee cannot be set directly. "
                            "Use coupon_code for discounts; delivery fees are calculated server-side."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if "notes" in request.data:
                cart.notes = request.data.get("notes", "")
            if "delivery_date" in request.data:
                delivery_date = request.data.get("delivery_date")
                cart.delivery_date = delivery_date if delivery_date else None
            if "is_home_delivery" in request.data:
                cart.is_home_delivery = request.data.get("is_home_delivery", True)

            switched_order_type = False
            if "holiday_event" in request.data:
                holiday_response, unavailable = self._apply_holiday_choice(
                    cart,
                    request.data.get("holiday_event"),
                    request.data.get("remove_unavailable") in (True, "true", "1", 1),
                )
                if holiday_response is not None:
                    return holiday_response
                if unavailable:
                    # Confirmed by the customer (``remove_unavailable``): only now do the
                    # lines that don't fit the new order type leave the basket.
                    CartItem.objects.filter(
                        pk__in=[item.pk for item in unavailable]
                    ).delete()
                    switched_order_type = True

            if "coupon_code" in request.data:
                from api.checkout_security import apply_coupon_to_cart

                _amount, coupon_error = apply_coupon_to_cart(
                    cart, request.data.get("coupon_code")
                )
                if coupon_error:
                    transaction.set_rollback(True)  # keep any lines removed above
                    return Response(
                        {"error": coupon_error},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            # If recalculate_delivery is True, calculate delivery fee and type automatically
            if (
                switched_order_type
                or request.data.get("recalculate_delivery", False)
                or ("is_home_delivery" in request.data)
            ):
                self._calculate_delivery_type_and_fee(cart)

            cart.save()
            serializer = CartSerializer(cart)
            return Response(serializer.data, status=status.HTTP_200_OK)

        except Cart.DoesNotExist:
            return Response(
                {"error": gettext("Cart not found")}, status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @staticmethod
    def drop_inactive_lines(cart) -> bool:
        """
        Drop switched-off products from ``cart`` and redo its delivery type and fee (a
        dropped "sent by post" line may have made it a parcel). True if any were dropped.
        Used by the cart, checkout and payment, so none of them keeps a stale fee.
        """
        if not cart.drop_inactive_items():
            return False
        CartView._calculate_delivery_type_and_fee(cart)
        cart.save(
            update_fields=["is_home_delivery", "delivery_fee", "holiday_event", "updated_at"]
        )
        return True

    @staticmethod
    def _apply_holiday_choice(cart, raw_event_id, remove_unavailable=False):
        """
        Set or clear the cart's order type (holiday occasion).

        Returns ``(error Response | None, lines to remove)``. Lines whose product can't
        be ordered for the new order type are never dropped silently: without
        ``remove_unavailable`` the change is refused with 409 and the list of lines;
        with it, the caller removes them together with the change.
        """
        from api.models import HolidayEvent
        from api.services.holidays import (
            UNAVAILABLE_CODE,
            UNAVAILABLE_ITEMS_CODE,
            holiday_choice_error,
            order_type_error_body,
            unavailable_cart_items,
        )

        event = None
        if raw_event_id not in (None, "", 0, "0", False):
            try:
                event = HolidayEvent.objects.get(pk=int(raw_event_id))
            except (HolidayEvent.DoesNotExist, TypeError, ValueError):
                event = None

            error = holiday_choice_error(event, cart)
            if error:
                return (
                    Response(
                        {"error": error, "code": UNAVAILABLE_CODE},
                        status=status.HTTP_400_BAD_REQUEST,
                    ),
                    [],
                )

        unavailable = []
        if (event.pk if event else None) != cart.holiday_event_id:
            unavailable = unavailable_cart_items(
                cart.items.select_related("product"), event
            )
            if unavailable and not remove_unavailable:
                return (
                    Response(
                        order_type_error_body(unavailable, event, UNAVAILABLE_ITEMS_CODE),
                        status=status.HTTP_409_CONFLICT,
                    ),
                    [],
                )
        cart.holiday_event = event
        return None, unavailable

    @staticmethod
    def _calculate_delivery_type_and_fee(cart):
        """
        Calculate delivery type and fee automatically based on cart contents.
        Uses Royal Mail pricing for post-delivery group categories.
        Parcel (post) carts can't be holiday orders, so their occasion is cleared.
        """
        from decimal import Decimal

        from api.services.post_delivery_categories import (
            product_has_post_delivery_category,
        )
        from shipping.sendcloud_shipping import ShippingService

        items = cart.items.select_related("product").all()

        if not items.exists():
            cart.is_home_delivery = True
            cart.delivery_fee = Decimal("0")
            return

        all_post_delivery = all(
            item.product and product_has_post_delivery_category(item.product)
            for item in items
        )

        if all_post_delivery:
            # All lines are in the post-delivery category group — Royal Mail pricing
            cart.is_home_delivery = False
            if isinstance(cart, Cart):
                cart.holiday_event = None
            total_weight = ShippingService.parcel_weight_kg_from_line_items(items)
            cart.delivery_fee = ShippingService.get_delivery_fee_by_weight(
                total_weight
            )
        else:
            cart.is_home_delivery = True
            cart.delivery_fee = (
                Decimal("0") if cart.sum_price >= Decimal("200") else Decimal("10")
            )

    def delete(self, request):
        """Remove a product from cart or clear entire cart."""
        if not request.user.is_authenticated:
            return Response(
                {"error": gettext("Authentication required")},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # Support both product_id and productId for frontend compatibility
        product_id = request.data.get("product_id") or request.data.get("productId")

        try:
            cart = Cart.objects.get(user=request.user)

            if product_id:
                # Remove specific item
                cart_item = CartItem.objects.get(cart=cart, product_id=product_id)
                cart_item.delete()

                # Recalculate delivery fee after removing item
                self._calculate_delivery_type_and_fee(cart)
                cart.save()

                return Response(
                    {"message": gettext("Product removed from cart")}, status=status.HTTP_200_OK
                )
            else:
                # Clear entire cart
                cart.items.all().delete()

                # Recalculate delivery fee (should be 0 for empty cart)
                self._calculate_delivery_type_and_fee(cart)
                cart.save()

                return Response({"message": gettext("Cart cleared")}, status=status.HTTP_200_OK)

        except Cart.DoesNotExist:
            return Response(
                {"error": gettext("Cart not found")}, status=status.HTTP_404_NOT_FOUND
            )
        except CartItem.DoesNotExist:
            return Response(
                {"error": gettext("Product not in cart")}, status=status.HTTP_404_NOT_FOUND
            )


class UserOrdersView(APIView):
    """View for loading past orders of a specific user (admin functionality)."""

    permission_classes = [IsAuthenticated]

    def get(self, request, user_id):
        """Get all orders for a specific user."""
        # Check if the requesting user is staff/admin
        if not request.user.is_staff:
            return Response(
                {"error": gettext("Permission denied. Admin access required.")},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            # Get the target user
            from django.contrib.auth import get_user_model

            User = get_user_model()
            target_user = User.objects.get(id=user_id)

            # Get user's orders with filtering and pagination
            orders = Order.objects.filter(customer=target_user).prefetch_related(
                "items__product"
            )

            # Filtering
            status_filter = request.query_params.get("status")
            if status_filter:
                orders = orders.filter(status=status_filter)

            # Date filtering
            date_from = request.query_params.get("date_from")
            date_to = request.query_params.get("date_to")
            if date_from:
                orders = orders.filter(created_at__date__gte=date_from)
            if date_to:
                orders = orders.filter(created_at__date__lte=date_to)

            # Delivery date filtering
            delivery_date_from = request.query_params.get("delivery_date_from")
            delivery_date_to = request.query_params.get("delivery_date_to")
            if delivery_date_from:
                orders = orders.filter(delivery_date__gte=delivery_date_from)
            if delivery_date_to:
                orders = orders.filter(delivery_date__lte=delivery_date_to)

            # Sorting
            sort = request.query_params.get("sort", "-created_at")
            if sort in [
                "created_at",
                "-created_at",
                "order_date",
                "-order_date",
                "delivery_date",
                "-delivery_date",
                "total_price",
                "-total_price",
            ]:
                if sort == "order_date":
                    sort = "created_at"
                elif sort == "-order_date":
                    sort = "-created_at"
                # total_price is a Python @property; annotate at the DB level
                if sort in ("total_price", "-total_price"):
                    orders = _annotate_total_for_sort(orders)
                    sort = (
                        "_total_sort" if sort == "total_price" else "-_total_sort"
                    )
                orders = orders.order_by(sort)

            # Pagination
            limit = int(request.query_params.get("limit", 20))
            offset = int(request.query_params.get("offset", 0))

            total_count = orders.count()
            orders = orders[offset : offset + limit]

            serializer = OrderSerializer(orders, many=True)

            response_data = {
                "results": serializer.data,
                "count": total_count,
                "next": (
                    f"?limit={limit}&offset={offset + limit}"
                    if offset + limit < total_count
                    else None
                ),
                "previous": (
                    f"?limit={limit}&offset={max(0, offset - limit)}"
                    if offset > 0
                    else None
                ),
                "limit": limit,
                "offset": offset,
                "user": {
                    "id": target_user.id,
                    "name": (
                        target_user.name
                        if hasattr(target_user, "name")
                        else target_user.username
                    ),
                    "email": target_user.email,
                },
            }

            return Response(response_data)

        except User.DoesNotExist:
            return Response(
                {"error": gettext("User not found")}, status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


class PresignedUploadView(APIView):
    """
    Generate presigned URLs for uploading product images to Cloudflare R2.
    Requires authentication.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        """
        Generate a presigned URL for uploading an image.

        Request body:
        {
            "filename": "image.jpg",
            "content_type": "image/jpeg",
            "product_id": 123  // optional
            "file_size": 1024000  // optional, in bytes
        }

        Response:
        {
            "presigned_url": "https://...",
            "public_url": "https://...",
            "object_key": "products/...",
            "required_headers": {
                "Content-Type": "image/jpeg"
            }
        }
        """
        filename = request.data.get("filename")
        content_type = request.data.get("content_type")
        product_id = request.data.get("product_id")
        file_size = request.data.get("file_size")

        # Validation
        if not filename:
            return Response(
                {"error": gettext("filename is required")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not content_type:
            return Response(
                {"error": gettext("content_type is required")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate file extension
        try:
            validate_image_file_extension(filename)
        except Exception as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate image type
        if not validate_image_type(content_type):
            return Response(
                {
                    "error": f"Invalid image type. Allowed types: {', '.join(settings.ALLOWED_IMAGE_TYPES)}"
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate file size if provided
        if file_size and not validate_image_size(file_size):
            max_size_mb = settings.MAX_IMAGE_SIZE / (1024 * 1024)
            return Response(
                {"error": f"File size exceeds maximum allowed size of {max_size_mb}MB"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate product exists if product_id is provided
        if product_id:
            try:
                Product.objects.filter(active=True).get(id=product_id)
            except Product.DoesNotExist:
                return Response(
                    {"error": gettext("Product not found")},
                    status=status.HTTP_404_NOT_FOUND,
                )

        try:
            # Generate unique object key
            object_key = generate_unique_object_key(filename, product_id)

            # Generate presigned URL
            upload_data = generate_presigned_upload_url(object_key, content_type)

            return Response(upload_data, status=status.HTTP_200_OK)

        except Exception as e:
            return Response(
                {"error": f"Failed to generate presigned URL: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class CompressedImageUploadView(APIView):
    """
    Direct image upload endpoint with automatic compression.
    Accepts multipart/form-data file uploads, compresses them, and uploads to R2.
    Requires authentication.
    """

    permission_classes = [IsAuthenticated]
    # Global DEFAULT_PARSER_CLASSES is JSON-only; this endpoint needs file uploads.
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        """
        Upload and compress an image file.

        Request:
        - multipart/form-data with 'image' field containing the file
        - Optional 'product_id' field
        - Optional 'max_width' field (default: 1920)
        - Optional 'max_height' field (default: 1920)
        - Optional 'quality' field (default: 85, range: 1-100)

        Response:
        {
            "public_url": "https://...",
            "object_key": "products/...",
            "content_type": "image/jpeg",
            "original_size": 1024000,
            "compressed_size": 256000,
            "compression_ratio": 75.0
        }
        """
        # Check if image file is provided
        if "image" not in request.FILES:
            return Response(
                {
                    "error": gettext("No image file provided. Use 'image' field in multipart/form-data.")
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        image_file = request.FILES["image"]
        filename = image_file.name

        # Validate file extension
        try:
            validate_image_file_extension(filename)
        except Exception as e:
            return Response(
                {"error": str(e)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate content type
        content_type = image_file.content_type
        if not validate_image_type(content_type):
            return Response(
                {
                    "error": f"Invalid image type. Allowed types: {', '.join(settings.ALLOWED_IMAGE_TYPES)}"
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate file size
        if not validate_image_size(image_file.size):
            max_size_mb = settings.MAX_IMAGE_SIZE / (1024 * 1024)
            return Response(
                {"error": f"File size exceeds maximum allowed size of {max_size_mb}MB"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Optional folder (e.g. reviews/temp) or product_id for key prefix
        folder = (request.data.get("folder") or "").strip() or None
        if folder:
            allowed_prefixes = (
                "products/",
                "reviews/",
                "categories/",
                "category-groups/",
            )
            if (
                not folder.startswith(allowed_prefixes)
                or ".." in folder
                or folder.startswith("/")
            ):
                return Response(
                    {"error": gettext("Invalid folder. Use a reviews/ or products/ prefix.")},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        product_id = None
        if not folder and request.data.get("product_id"):
            try:
                product_id = int(request.data.get("product_id"))
                Product.objects.get(id=product_id)
            except (ValueError, Product.DoesNotExist):
                return Response(
                    {"error": gettext("Invalid product_id")},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        try:
            max_width = int(request.data.get("max_width", 1920))
            max_height = int(request.data.get("max_height", 1920))
            quality = int(request.data.get("quality", 85))
            if quality < 1 or quality > 100:
                return Response(
                    {"error": gettext("Quality must be between 1 and 100")},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        except ValueError:
            return Response(
                {
                    "error": gettext(
                        "Invalid compression parameters. "
                        "max_width, max_height, and quality must be integers."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            image_file.seek(0)
            file_content = image_file.read()
            upload_result = upload_compressed_image_to_r2(
                file_content,
                filename,
                product_id=product_id,
                folder=folder,
                max_width=max_width,
                max_height=max_height,
                quality=quality,
            )
            return Response(upload_result, status=status.HTTP_201_CREATED)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response(
                {"error": f"Failed to upload image: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
