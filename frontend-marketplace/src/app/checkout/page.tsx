"use client";
import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/contexts/AuthContext";
import { getAuthUrl } from "@/utils/authHelpers";
import { useCart } from "@/contexts/CartContext";
import CheckoutProgress from "@/components/CheckoutProgress";
import { Input } from "@/components/ui/Input";
import { Textarea } from "@/components/ui/Textarea";
import { httpClient, type HttpError } from "@/utils/httpClient";
import DeliveryFeeInfo from "@/components/DeliveryFeeInfo";
import LoadingSpinner from "@/components/LoadingSpinner";
// import StripeProvider from "@/components/StripeProvider";
// import StripePaymentForm from "@/components/StripePaymentForm";
import { Button } from "@/components/ui/Button";
import OrderReviewItem from "@/components/OrderReviewItem";
import DiscountDisplay from "@/components/cart/DiscountDisplay";
import PromoDiscountDisplay from "@/components/cart/PromoDiscountDisplay";
import DeliveryFeeDisplay from "@/components/cart/DeliveryFeeDisplay";
import SubtotalDisplay from "@/components/cart/SubtotalDisplay";
import TotalDisplay from "@/components/cart/TotalDisplay";
import ShipmentQuoteOptions from "@/components/ShipmentQuoteOptions";
import {
  useShipmentQuoteOptions,
  type ShipmentQuoteOption,
} from "@/hooks/useShipmentQuoteOptions";
import { applyLatinScriptErrors } from "@/utils/latinValidation";
import { useSeason } from "@/contexts/SeasonContext";
import OccasionPicker from "@/components/holiday/OccasionPicker";
import HolidayFeeDisplay from "@/components/cart/HolidayFeeDisplay";
import {
  CART_ITEMS_REMOVED_CODE,
  HOLIDAY_UNAVAILABLE_CODE,
  PRODUCT_UNAVAILABLE_CODE,
  type CartHolidayFields,
} from "@/lib/holidayApi";

interface ShippingFormData {
  first_name: string;
  surname: string;
  email: string;
  phone: string;
  address_line: string;
  address_line2: string;
  city: string;
  postal_code: string;
  notes: string;
  saveShippingInfo: boolean;
  bill_use_delivery_address: boolean;
  bill_company_name: string;
  bill_contact_name: string;
  bill_address_line: string;
  bill_address_line2: string;
  bill_city: string;
  bill_postal_code: string;
}

// Payment form data is now handled by Stripe Elements

interface ProfileData {
  user: {
    id: number;
    name: string;
    first_name?: string | null;
    surname?: string | null;
    email: string;
  };
  profile: {
    phone: string;
    bill_company_name?: string;
    bill_contact_name?: string;
    bill_address_line?: string;
    bill_address_line2?: string;
    bill_city?: string;
    bill_postal_code?: string;
  } | null;
  address: {
    address_line: string;
    address_line2: string;
    city: string;
    postal_code: string;
  } | null;
}

interface OrderItem {
  id: number;
  product?: {
    id: number;
    name: string;
    price: string;
    image_url?: string | null;
    description?: string;
  };
  product_name?: string;
  product_price?: string;
  product_image_url?: string | null;
  quantity: number;
  total_price?: string;
  get_total_price?: string;
}

interface CartData extends CartHolidayFields {
  id: number;
  items: Array<{
    id: number;
    product: number;
    product_name: string;
    product_price: string;
    quantity: string;
    total_price: string;
    added_date: string;
    free_quantity?: string;
    promo_discount?: string;
  }>;
  notes?: string;
  delivery_date?: string | null;
  is_home_delivery?: boolean;
  delivery_fee?: string;
  discount?: string;
  promo_discount?: string;
  promo_free_units?: number;
  promo_eligible_quantity?: number;
  promo_units_to_next_free?: number;
  promo_label?: string;
  sum_price?: string;
  total_price?: string;
  total_items?: number;
  created_at?: string;
  updated_at?: string;
}

interface OrderDetails {
  id: number;
  customer?: {
    id: number;
    name: string;
    first_name?: string | null;
    surname?: string | null;
    email: string;
  };
  customer_name?: string;
  customer_first_name?: string;
  customer_surname?: string;
  customer_phone?: string;
  customer_address?: string;
  notes?: string;
  delivery_date?: string | null;
  is_home_delivery?: boolean;
  delivery_fee?: string;
  discount?: string;
  order_date?: string;
  status?: string;
  invoice_link?: string;
  items?: OrderItem[];
  sum_price?: string;
  total_price?: string;
  total_items?: number;
  paymentIntent?: {
    id: string;
    status: string;
    amount: number;
    currency: string;
  };
  shippingInfo?: {
    email: string;
    phone: string;
    address_line: string;
    address_line2: string;
    city: string;
    postal_code: string;
  };
}

export default function CheckoutPage() {
  const router = useRouter();
  const pathname = usePathname();
  const { user, token } = useAuth();
  const { cart, clearCart, reloadCart, isLoading: cartIsLoading } = useCart();
  const { syncFromCart } = useSeason();

  // Redirect if not authenticated
  useEffect(() => {
    if (!user && !token) {
      router.push(getAuthUrl({ next: pathname }));
    }
  }, [user, token, router, pathname]);

  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const placingOrderRef = useRef(false);
  const [orderCompleted, setOrderCompleted] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  // const [clientSecret, setClientSecret] = useState<string | null>(null);
  const [checkoutStep] = useState<1 | 2 | 3>(2); // 1=Cart, 2=Shipping & Payment, 3=Review
  const [orderDetails] = useState<OrderDetails | null>(null);
  const [cartData, setCartData] = useState<CartData | null>(null);
  const [couponCode, setCouponCode] = useState("");
  const [appliedCoupon, setAppliedCoupon] = useState<string | null>(null);

  // Shipping options state
  const {
    options: shipmentQuoteOptions,
    loading: shipmentQuoteLoading,
    error: shipmentQuoteError,
    fetchShipmentQuotes,
    clearOptions: clearShipmentQuotes,
  } = useShipmentQuoteOptions();
  const [selectedShipmentQuote, setSelectedShipmentQuote] =
    useState<ShipmentQuoteOption | null>(null);

  // Redirect if cart is empty (but not if we're showing order review).
  useEffect(() => {
    if (
      cartData !== null &&
      cartData.items.length === 0 &&
      checkoutStep !== 3 &&
      !orderDetails &&
      !orderCompleted
    ) {
      router.push("/cart");
    }
  }, [cartData, router, checkoutStep, orderDetails, orderCompleted]);

  // Form states
  const [shippingForm, setShippingForm] = useState<ShippingFormData>({
    first_name: "",
    surname: "",
    email: "",
    phone: "",
    address_line: "",
    address_line2: "",
    city: "",
    postal_code: "",
    notes: "",
    saveShippingInfo: false,
    bill_use_delivery_address: true,
    bill_company_name: "",
    bill_contact_name: "",
    bill_address_line: "",
    bill_address_line2: "",
    bill_city: "",
    bill_postal_code: "",
  });

  // Payment form is now handled by Stripe Elements

  // Fetch cart data with metadata
  const fetchCartData = useCallback(async () => {
    if (!user) return;

    try {
      const data = await httpClient.get<CartData>("/api/cart/");
      setCartData(data);
      syncFromCart(data);

      // Pre-populate notes from cart if available
      if (data.notes && !shippingForm.notes) {
        setShippingForm((prev) => ({
          ...prev,
          notes: data.notes || "",
        }));
      }

      // If cart has discount, set applied coupon
      if (data.discount && parseFloat(data.discount) > 0) {
        setAppliedCoupon("save10"); // Assume save10 if discount exists
      }
    } catch (error) {
      console.error("Failed to fetch cart data:", error);
    }
  }, [user, shippingForm.notes, syncFromCart]);

  // Refetch cart metadata when CartContext finishes loading from the API.
  useEffect(() => {
    if (user && !cartIsLoading) {
      fetchCartData();
    }
  }, [user, cartIsLoading, fetchCartData]);

  // While the cart context is loading, drop stale cartData so the UI shows a spinner.
  const wasCartLoadingRef = useRef(false);
  useEffect(() => {
    if (cartIsLoading && !wasCartLoadingRef.current) {
      setCartData(null);
    }
    wasCartLoadingRef.current = cartIsLoading;
  }, [cartIsLoading]);

  // Save/update all cart information when entering checkout
  // This ensures cart metadata is synced before order creation
  useEffect(() => {
    if (user && cartData && checkoutStep === 2 && cart.length > 0) {
      const updateCartInfo = async () => {
        try {
          const updates: {
            recalculate_delivery?: boolean;
            delivery_fee?: string;
            notes?: string;
          } = {};
          let needsUpdate = false;

          // Calculate and save delivery fee
          if (cartData.is_home_delivery) {
            // For home delivery, use backend calculation
            const currentDeliveryFee = cartData.delivery_fee
              ? parseFloat(cartData.delivery_fee)
              : 0;
            if (!cartData.delivery_fee || currentDeliveryFee === 0) {
              updates.recalculate_delivery = true;
              needsUpdate = true;
            }
          }
          // Post-delivery fee is synced when quotes load or the customer picks a method —
          // not here, so choosing an option does not trigger another quote fetch.

          // Ensure notes are saved (if they exist in shipping form but not in cart)
          if (shippingForm.notes && shippingForm.notes !== cartData.notes) {
            updates.notes = shippingForm.notes;
            needsUpdate = true;
          }

          // Update cart if any changes are needed
          if (needsUpdate) {
            await httpClient.put("/api/cart/", updates);
            await fetchCartData();
          }
        } catch (error) {
          console.error("Failed to update cart information:", error);
        }
      };

      updateCartInfo();
    }
  }, [
    user,
    cartData,
    checkoutStep,
    cart.length,
    shippingForm.notes,
    fetchCartData,
  ]);

  // All values come from cart model - single source of truth
  const cartSubtotal = cartData?.sum_price ? parseFloat(cartData.sum_price) : 0;
  const cartDiscount = cartData?.discount ? parseFloat(cartData.discount) : 0;
  const cartPromoDiscount = cartData?.promo_discount
    ? parseFloat(String(cartData.promo_discount))
    : 0;
  const cartPromoFreeUnits = Number(cartData?.promo_free_units ?? 0);
  const cartPromoUnitsToNextFree = Number(
    cartData?.promo_units_to_next_free ?? 0
  );
  const cartDeliveryFee = cartData?.delivery_fee
    ? parseFloat(cartData.delivery_fee)
    : 0;
  const cartIsHomeDelivery = cartData?.is_home_delivery ?? true;
  // Holiday rate (Christmas / New Year) — server-computed, already in total_price.
  const cartHolidayEvent = cartData?.holiday_event ?? null;
  const cartHolidayPercent = parseFloat(cartData?.holiday_fee_percent ?? "0") || 0;
  const cartHolidayFee = parseFloat(cartData?.holiday_fee_amount ?? "0") || 0;
  const cartTotal = cartData?.total_price
    ? parseFloat(cartData.total_price)
    : 0;
  const cartTotalWeight =
    cartData?.items?.reduce(
      (sum, item) => sum + (parseFloat(item.quantity) || 0),
      0
    ) || 0;
  const isOverweightSausageOrder = !cartIsHomeDelivery && cartTotalWeight > 20;

  /** Post delivery: explicit selection, or the single weight-assigned quote from the API. */
  const resolvedPostShipmentQuote = useMemo((): ShipmentQuoteOption | null => {
    if (cartIsHomeDelivery) {
      return null;
    }
    if (selectedShipmentQuote) {
      return selectedShipmentQuote;
    }
    if (shipmentQuoteOptions.length === 1) {
      return shipmentQuoteOptions[0];
    }
    return null;
  }, [cartIsHomeDelivery, selectedShipmentQuote, shipmentQuoteOptions]);

  // Check if address is filled (required for delivery fee calculation)
  const isAddressFilled = Boolean(
    shippingForm.postal_code.trim() && shippingForm.address_line.trim()
  );

  // Calculate delivery fee - use API price from selected shipping option, or first available option
  const getDeliveryFeeFromAPI = (): number => {
    // If address is not filled, don't use any delivery fee
    if (!isAddressFilled) {
      return 0;
    }

    if (cartIsHomeDelivery) {
      return cartDeliveryFee;
    }

    if (isOverweightSausageOrder) {
      return 0;
    }

    // For post delivery, use weight-assigned or customer-selected courier quote
    if (resolvedPostShipmentQuote) {
      return parseFloat(resolvedPostShipmentQuote.price);
    }

    // If address is filled but no shipping options yet, don't use cart fee
    // Wait for shipping options to be fetched
    return 0;
  };

  const apiDeliveryFee = getDeliveryFeeFromAPI();

  // Helper function to get delivery fee reasoning (simplified for display)
  const getDeliveryFeeReasoning = () => {
    if (!isAddressFilled) {
      return "Enter address to calculate delivery fee";
    }
    if (isOverweightSausageOrder) {
      return "We can ship sausage orders up to 20kg. Please split your order or contact us for assistance.";
    }
    if (cartDeliveryFee === 0 && cartIsHomeDelivery) {
      return "Free delivery";
    }
    if (cartIsHomeDelivery) {
      return "Standard home delivery fee";
    }
    // Post delivery - show API price
    if (resolvedPostShipmentQuote) {
      return `Royal Mail shipping: £${parseFloat(
        resolvedPostShipmentQuote.price
      ).toFixed(2)}`;
    }
    return "Calculating delivery fee...";
  };

  // Calculate display delivery fee - use API price for post delivery, otherwise cart fee
  // Only use delivery fee if address is filled
  const displayDeliveryFee =
    !isAddressFilled
      ? 0
      : !cartIsHomeDelivery
        ? apiDeliveryFee
        : cartDeliveryFee;

  // Calculate display total - only include delivery fee if address is filled
  const displayTotal = !isAddressFilled
    ? cartSubtotal + cartHolidayFee - cartDiscount - cartPromoDiscount // No delivery fee if address not filled
    : !cartIsHomeDelivery
      ? cartSubtotal + apiDeliveryFee - cartDiscount - cartPromoDiscount
      : cartTotal;

  const deliveryDisplayProps = {
    deliveryFee: displayDeliveryFee,
    addressPending: !isAddressFilled,
    isFree:
      isAddressFilled && displayDeliveryFee === 0 && cartIsHomeDelivery,
    reasoning: getDeliveryFeeReasoning(),
    hasSausages: !cartIsHomeDelivery,
    weight: cartTotalWeight,
    dependsOnCourier:
      isAddressFilled &&
      ((!cartIsHomeDelivery && shipmentQuoteOptions.length === 0) ||
        isOverweightSausageOrder),
    overweight: isOverweightSausageOrder,
  };

  // Coupon code handlers
  const handleApplyCoupon = async () => {
    if (
      typeof couponCode === "string" &&
      couponCode.toLowerCase() === "save10"
    ) {
      try {
        // Server applies coupon rate — never send a raw discount amount
        await httpClient.put("/api/cart/", {
          coupon_code: "save10",
        });

        setAppliedCoupon(couponCode);
        setCouponCode("");

        // Refetch cart data to get updated values
        await fetchCartData();
      } catch (error) {
        console.error("Failed to apply coupon:", error);
      }
    }
  };

  const handleRemoveCoupon = async () => {
    try {
      // Remove coupon server-side
      await httpClient.put("/api/cart/", {
        coupon_code: "",
      });

      setAppliedCoupon(null);

      // Refetch cart data to get updated values
      await fetchCartData();
    } catch (error) {
      console.error("Failed to remove coupon:", error);
    }
  };

  // Fetch user profile data
  const fetchProfileData = useCallback(async () => {
    if (!user) return;

    try {
      setLoading(true);
      const data = await httpClient.get<ProfileData>("/api/auth/profile/");

      // Pre-populate form with existing data
      setShippingForm({
        first_name: data.user.first_name?.trim() || "",
        surname: data.user.surname?.trim() || "",
        email: data.user.email || "",
        phone: data.profile?.phone || "",
        address_line: data.address?.address_line || "",
        address_line2: data.address?.address_line2 || "",
        city: data.address?.city || "",
        postal_code: data.address?.postal_code || "",
        notes: "",
        saveShippingInfo: false,
        bill_use_delivery_address: true,
        bill_company_name: data.profile?.bill_company_name || "",
        bill_contact_name: data.profile?.bill_contact_name || "",
        bill_address_line: data.profile?.bill_address_line || "",
        bill_address_line2: data.profile?.bill_address_line2 || "",
        bill_city: data.profile?.bill_city || "",
        bill_postal_code: data.profile?.bill_postal_code || "",
      });
    } catch (error) {
      console.error("Failed to fetch profile:", error);
    } finally {
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    fetchProfileData();
  }, [fetchProfileData]);

  // Update cart notes when user changes them
  const updateCartNotes = useCallback(
    async (notes: string) => {
      if (!user) return;

      try {
        await httpClient.put("/api/cart/", {
          notes: notes,
        });
        // Refetch cart data to get updated values
        await fetchCartData();
      } catch (error) {
        console.error("Failed to update cart notes:", error);
      }
    },
    [user, fetchCartData]
  );

  // Update notes in cart when shipping form notes change (debounced)
  useEffect(() => {
    if (!user || !cartData) return;

    const timeoutId = setTimeout(() => {
      if (shippingForm.notes !== cartData.notes) {
        updateCartNotes(shippingForm.notes);
      }
    }, 500); // Debounce by 500ms

    return () => clearTimeout(timeoutId);
  }, [shippingForm.notes, user, cartData, updateCartNotes]);

  const shipmentAddressKey = useMemo(
    () =>
      [
        shippingForm.address_line.trim(),
        shippingForm.address_line2.trim(),
        shippingForm.city.trim(),
        shippingForm.postal_code.trim(),
      ].join("|"),
    [
      shippingForm.address_line,
      shippingForm.address_line2,
      shippingForm.city,
      shippingForm.postal_code,
    ]
  );

  const shipmentCartKey = useMemo(
    () =>
      cart
        .map((item) => `${item.productId}:${item.quantity}`)
        .sort()
        .join(","),
    [cart]
  );

  const shipmentCartItemsRef = useRef<
    Array<{ product: number; quantity: string }>
  >([]);

  useEffect(() => {
    shipmentCartItemsRef.current = cart.map((item) => ({
      product: item.productId,
      quantity: String(item.quantity),
    }));
  }, [cart]);

  // Fetch post-delivery quotes when address or cart lines change (not on option pick).
  useEffect(() => {
    if (cartIsHomeDelivery) {
      clearShipmentQuotes();
      setSelectedShipmentQuote(null);
      return;
    }

    if (loading || cartIsLoading || shipmentCartItemsRef.current.length === 0) {
      return;
    }

    const [addressLine, addressLine2, city, postalCode] =
      shipmentAddressKey.split("|");

    if (!addressLine || !city || !postalCode) {
      clearShipmentQuotes();
      setSelectedShipmentQuote(null);
      return;
    }

    const timeoutId = setTimeout(() => {
      setSelectedShipmentQuote(null);
      void fetchShipmentQuotes(
        {
          country: "GB",
          postal_code: postalCode,
          city,
          address_line: addressLine,
          address_line2: addressLine2,
        },
        shipmentCartItemsRef.current.map((item) => ({
          product_id: item.product,
          quantity: item.quantity,
        }))
      );
    }, 600);

    return () => clearTimeout(timeoutId);
  }, [
    loading,
    cartIsLoading,
    cartIsHomeDelivery,
    shipmentAddressKey,
    shipmentCartKey,
    fetchShipmentQuotes,
    clearShipmentQuotes,
  ]);

  // Handle courier quote selection (Sendcloud method id → order later)
  const handleSelectShipmentQuote = useCallback(
    async (optionId: number) => {
      const option = shipmentQuoteOptions.find((opt) => opt.id === optionId);
      if (!option) return;

      setSelectedShipmentQuote(option);

      // Update cart delivery fee locally — do not re-fetch courier quotes.
      if (!cartIsHomeDelivery && user) {
        try {
          await httpClient.put("/api/cart/", {
            delivery_fee: option.price,
          });
          setCartData((prev) =>
            prev ? { ...prev, delivery_fee: option.price } : prev
          );
        } catch (error) {
          console.error("Failed to update delivery fee:", error);
        }
      }
    },
    [shipmentQuoteOptions, cartIsHomeDelivery, user]
  );

  // Auto-select and sync fee when the API returns exactly one courier option (after address fetch).
  useEffect(() => {
    if (cartIsHomeDelivery || !user) {
      return;
    }
    if (shipmentQuoteOptions.length !== 1) {
      return;
    }
    const only = shipmentQuoteOptions[0];
    if (selectedShipmentQuote?.id === only.id) {
      return;
    }
    setSelectedShipmentQuote(only);
    void httpClient
      .put("/api/cart/", { delivery_fee: only.price })
      .then(() => {
        setCartData((prev) =>
          prev ? { ...prev, delivery_fee: only.price } : prev
        );
      })
      .catch((error) => {
        console.error("Failed to update delivery fee:", error);
      });
  }, [
    cartIsHomeDelivery,
    user,
    shipmentQuoteOptions,
    selectedShipmentQuote?.id,
  ]);

  // Create payment intent when component mounts - using cart total
  // const createPaymentIntent = useCallback(async () => {
  //   // Use displayTotal for payment intent (includes shipping price if selected)
  //   const totalForPayment = displayTotal > 0 ? displayTotal : cartTotal;
  //   if (!user || totalForPayment <= 0) return;

  //   try {
  //     const response = await httpClient.post<{
  //       client_secret: string;
  //       payment_intent_id: string;
  //     }>("/api/payments/create-payment-intent/", {
  //       amount: Math.round(totalForPayment * 100), // Convert to cents
  //       currency: "gbp",
  //       metadata: {
  //         user_id: user.id.toString(),
  //         order_type: "food_delivery",
  //       },
  //     });

  //     setClientSecret(response.client_secret);
  //   } catch (error) {
  //     console.error("Failed to create payment intent:", error);
  //     setErrors({ payment: "Failed to initialize payment. Please try again." });
  //   }
  // }, [user, cartTotal, displayTotal]);

  // useEffect(() => {
  //   if (user && (displayTotal > 0 || cartTotal > 0) && cartData) {
  //     createPaymentIntent();
  //   }
  // }, [user, cartTotal, displayTotal, cartData, createPaymentIntent]);

  // Form validation for shipping fields
  const validateShippingForm = (): boolean => {
    const newErrors: Record<string, string> = {};

    // Required field validation
    if (!shippingForm.first_name.trim()) {
      newErrors.first_name = "First name is required";
    }

    if (!shippingForm.surname.trim()) {
      newErrors.surname = "Surname is required";
    }

    if (!shippingForm.email.trim()) {
      newErrors.email = "Email address is required";
    } else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(shippingForm.email)) {
      newErrors.email = "Please enter a valid email address";
    }

    if (!shippingForm.phone.trim()) {
      newErrors.phone = "Phone number is required";
    } else if (
      !/^[\+]?[0-9\s\-\(\)]{10,}$/.test(shippingForm.phone.replace(/\s/g, ""))
    ) {
      newErrors.phone = "Please enter a valid phone number";
    }

    if (!shippingForm.address_line.trim()) {
      newErrors.address_line = "Address line 1 is required";
    }

    if (!shippingForm.city.trim()) {
      newErrors.city = "City is required";
    }

    if (!shippingForm.postal_code.trim()) {
      newErrors.postal_code = "Postal code is required";
    } else if (
      !/^[A-Z]{1,2}[0-9]{1,2}[A-Z]?[0-9][A-Z]{2}$/i.test(
        shippingForm.postal_code.replace(/\s/g, "")
      )
    ) {
      newErrors.postal_code = "Please enter a valid UK postal code";
    }

    if (!shippingForm.bill_use_delivery_address) {
      if (!shippingForm.bill_address_line.trim()) {
        newErrors.bill_address_line = "Billing address line 1 is required";
      }
      if (!shippingForm.bill_city.trim()) {
        newErrors.bill_city = "Billing city is required";
      }
      if (!shippingForm.bill_postal_code.trim()) {
        newErrors.bill_postal_code = "Billing postal code is required";
      } else if (
        !/^[A-Z]{1,2}[0-9]{1,2}[A-Z]?[0-9][A-Z]{2}$/i.test(
          shippingForm.bill_postal_code.replace(/\s/g, "")
        )
      ) {
        newErrors.bill_postal_code = "Please enter a valid UK postal code";
      }
    }

    applyLatinScriptErrors(
      {
        first_name: shippingForm.first_name,
        surname: shippingForm.surname,
        address_line: shippingForm.address_line,
        address_line2: shippingForm.address_line2,
        city: shippingForm.city,
        postal_code: shippingForm.postal_code,
        bill_company_name: shippingForm.bill_company_name,
        bill_contact_name: shippingForm.bill_contact_name,
        bill_address_line: shippingForm.bill_address_line,
        bill_address_line2: shippingForm.bill_address_line2,
        bill_city: shippingForm.bill_city,
        bill_postal_code: shippingForm.bill_postal_code,
      },
      newErrors
    );

    // Post delivery: quotes must load; then either one auto-assigned tier or explicit pick
    const addressCompleteForQuotes =
      shippingForm.address_line.trim() &&
      shippingForm.city.trim() &&
      shippingForm.postal_code.trim();

    if (!cartIsHomeDelivery && !isOverweightSausageOrder && addressCompleteForQuotes) {
      if (shipmentQuoteLoading) {
        newErrors.shipping = "Please wait for delivery quotes to load.";
      } else if (shipmentQuoteError) {
        newErrors.shipping = shipmentQuoteError;
      } else if (shipmentQuoteOptions.length === 0) {
        newErrors.shipping =
          "No courier delivery is available for this address. Check the postcode or contact us.";
      } else if (shipmentQuoteOptions.length > 1 && !selectedShipmentQuote) {
        newErrors.shipping = "Please select a shipping option";
      }
    }

    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  // Card formatting is now handled by Stripe Elements

  // Handle payment success
  // const handlePaymentSuccess = async (paymentIntent: {
  //   id: string;
  //   status: string;
  //   amount: number;
  //   currency: string;
  // }) => {
  //   setSubmitting(true);
  //   try {
  //     // Create order with payment intent ID and shipping info
  //     // If shipping option is selected, use its price as delivery_fee
  //     const orderData: {
  //       notes: string;
  //       discount: string;
  //       is_home_delivery: boolean;
  //       payment_intent_id: string;
  //       payment_status: string;
  //       address: {
  //         address_line: string;
  //         address_line2: string;
  //         city: string;
  //         postal_code: string;
  //         country: string;
  //       };
  //       delivery_fee: string;
  //       shipping_method_id?: number;
  //       shipping_carrier?: string;
  //       shipping_service_name?: string;
  //       shipping_cost?: string;
  //     } = {
  //       notes: cartData?.notes || shippingForm.notes,
  //       discount: cartData?.discount || "0",
  //       delivery_fee:
  //         selectedShipmentQuote?.price || cartData?.delivery_fee || "0",
  //       is_home_delivery: cartData?.is_home_delivery ?? true,
  //       payment_intent_id: paymentIntent.id,
  //       payment_status: "paid",
  //       address: {
  //         address_line: shippingForm.address_line,
  //         address_line2: shippingForm.address_line2,
  //         city: shippingForm.city,
  //         postal_code: shippingForm.postal_code,
  //         country: "GB", // Default to UK
  //       },
  //     };

  //     // If shipping option is selected, add shipping metadata
  //     if (selectedShipmentQuote?.price) {
  //       orderData.shipping_method_id = selectedShipmentQuote.id;
  //       orderData.shipping_carrier = selectedShipmentQuote.carrier;
  //       orderData.shipping_service_name = selectedShipmentQuote.name;
  //       orderData.shipping_cost = selectedShipmentQuote.price;
  //     }

  //     const order = await httpClient.post<{ id: number }>(
  //       "/api/orders/",
  //       orderData
  //     );

  //     setOrderCompleted(true);

  //     // Save shipping information if checkbox is checked
  //     if (shippingForm.saveShippingInfo) {
  //       try {
  //         await httpClient.put("/api/auth/profile/update/", {
  //           email: shippingForm.email,
  //           phone: shippingForm.phone,
  //           address: {
  //             address_line: shippingForm.address_line,
  //             address_line2: shippingForm.address_line2,
  //             city: shippingForm.city,
  //             postal_code: shippingForm.postal_code,
  //             country: "GB",
  //           },
  //         });
  //       } catch (profileError) {
  //         console.error("Failed to save shipping information:", profileError);
  //         // Don't block the order if profile saving fails
  //       }
  //     }

  //     // Clear cart context (backend already deleted the cart instance)
  //     clearCart();

  //     // Redirect to order detail page for successful confirmation
  //     router.push(`/orders/${order.id}`);
  //   } catch (error) {
  //     console.error("Order creation failed:", error);
  //     setErrors({
  //       submit:
  //         "Payment succeeded but order creation failed. Please contact support.",
  //     });
  //   } finally {
  //     setSubmitting(false);
  //   }
  // };

  // Handle payment error
  // const handlePaymentError = (error: string) => {
  //   setErrors({ payment: error });
  // };

  // Handle place order without payment
  const handlePlaceOrder = async () => {
    if (placingOrderRef.current || submitting) {
      return;
    }

    if (!validateShippingForm()) {
      return;
    }

    placingOrderRef.current = true;
    setSubmitting(true);
    try {
      // Create order without payment intent
      const orderData: {
        notes: string;
        coupon_code?: string;
        is_home_delivery: boolean;
        address: {
          address_line: string;
          address_line2: string;
          city: string;
          postal_code: string;
          country: string;
        };
        bill_use_delivery_address: boolean;
        billing_address?: {
          bill_company_name: string;
          bill_contact_name: string;
          bill_address_line: string;
          bill_address_line2: string;
          bill_city: string;
          bill_postal_code: string;
        };
        shipping_method_id?: number;
        first_name: string;
        surname: string;
        phone: string;
      } = {
        notes: cartData?.notes || shippingForm.notes,
        is_home_delivery: cartData?.is_home_delivery ?? true,
        first_name: shippingForm.first_name.trim(),
        surname: shippingForm.surname.trim(),
        phone: shippingForm.phone.trim(),
        address: {
          address_line: shippingForm.address_line,
          address_line2: shippingForm.address_line2,
          city: shippingForm.city,
          postal_code: shippingForm.postal_code,
          country: "GB", // Default to UK
        },
        bill_use_delivery_address: shippingForm.bill_use_delivery_address,
      };

      if (appliedCoupon) {
        orderData.coupon_code = appliedCoupon;
      } else if (cartDiscount > 0) {
        orderData.coupon_code = "save10";
      }

      // Separate billing only when unchecked — leave order billing empty when same as shipping.
      if (!shippingForm.bill_use_delivery_address) {
        orderData.billing_address = {
          bill_company_name: shippingForm.bill_company_name.trim(),
          bill_contact_name: shippingForm.bill_contact_name.trim(),
          bill_address_line: shippingForm.bill_address_line.trim(),
          bill_address_line2: shippingForm.bill_address_line2.trim(),
          bill_city: shippingForm.bill_city.trim(),
          bill_postal_code: shippingForm.bill_postal_code.trim(),
        };
      }

      // Post-delivery: only send method id — server re-quotes the price
      if (!cartIsHomeDelivery && resolvedPostShipmentQuote?.id) {
        orderData.shipping_method_id = resolvedPostShipmentQuote.id;
      }

      // Name, phone, and billing are required for invoices; persist before creating the order.
      try {
        await httpClient.put("/api/auth/profile/update/", {
          first_name: shippingForm.first_name.trim(),
          surname: shippingForm.surname.trim(),
          phone: shippingForm.phone.trim(),
          billing_address: {
            bill_company_name: shippingForm.bill_company_name.trim(),
            bill_contact_name: shippingForm.bill_contact_name.trim(),
            bill_address_line: shippingForm.bill_address_line.trim(),
            bill_address_line2: shippingForm.bill_address_line2.trim(),
            bill_city: shippingForm.bill_city.trim(),
            bill_postal_code: shippingForm.bill_postal_code.trim(),
          },
        });
      } catch (profileError) {
        console.error("Failed to save customer details:", profileError);
        const message =
          profileError &&
          typeof profileError === "object" &&
          "response" in profileError &&
          profileError.response &&
          typeof profileError.response === "object" &&
          "data" in profileError.response &&
          profileError.response.data &&
          typeof profileError.response.data === "object" &&
          "error" in profileError.response.data
            ? String(
                (profileError.response.data as { error: string }).error
              )
            : "Could not save your details. Please check the form and try again.";
        setErrors({
          submit: message,
        });
        return;
      }

      const order = await httpClient.post<{ id: number }>(
        "/api/orders/",
        orderData
      );

      setOrderCompleted(true);

      // Show a one-time “thank you” modal on the order details page.
      // This runs only for website checkout (this page) and is cleared after display.
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem("order_just_created_id", String(order.id));
      }

      // Save shipping information if checkbox is checked
      if (shippingForm.saveShippingInfo) {
        try {
          await httpClient.put("/api/auth/profile/update/", {
            first_name: shippingForm.first_name.trim(),
            surname: shippingForm.surname.trim(),
            email: shippingForm.email,
            phone: shippingForm.phone,
            address: {
              address_line: shippingForm.address_line,
              address_line2: shippingForm.address_line2,
              city: shippingForm.city,
              postal_code: shippingForm.postal_code,
              country: "GB",
            },
            billing_address: {
              bill_company_name: shippingForm.bill_company_name.trim(),
              bill_contact_name: shippingForm.bill_contact_name.trim(),
              bill_address_line: shippingForm.bill_address_line.trim(),
              bill_address_line2: shippingForm.bill_address_line2.trim(),
              bill_city: shippingForm.bill_city.trim(),
              bill_postal_code: shippingForm.bill_postal_code.trim(),
            },
          });
        } catch (profileError) {
          console.error("Failed to save shipping information:", profileError);
          // Don't block the order if profile saving fails
        }
      }

      // Clear cart context (backend already deleted the cart instance)
      clearCart();

      // Redirect to order detail page for successful confirmation
      router.push(`/orders/${order.id}`);
    } catch (error) {
      console.error("Order creation failed:", error);
      const errorData = (error as HttpError)?.response?.data;
      if (
        errorData &&
        typeof errorData === "object" &&
        ((errorData as { code?: unknown }).code === HOLIDAY_UNAVAILABLE_CODE ||
          (errorData as { code?: unknown }).code === PRODUCT_UNAVAILABLE_CODE)
      ) {
        // Holiday switched off, or a product no longer fits the order type: refresh so
        // the picker offers "Switch to regular" and the basket shows what to change.
        void fetchCartData();
      }
      if (
        errorData &&
        typeof errorData === "object" &&
        (errorData as { code?: unknown }).code === CART_ITEMS_REMOVED_CODE
      ) {
        // The server dropped switched-off products: refresh the summary and the badge.
        void fetchCartData();
        void reloadCart();
      }
      const message =
        error &&
        typeof error === "object" &&
        "message" in error &&
        typeof (error as { message: unknown }).message === "string"
          ? (error as { message: string }).message
          : "Failed to place order. Please try again.";
      const phoneRequired = /phone/i.test(message);
      const firstNameRequired = /first name/i.test(message);
      const surnameRequired = /surname/i.test(message);
      setErrors({
        ...(firstNameRequired ? { first_name: message } : {}),
        ...(surnameRequired ? { surname: message } : {}),
        ...(phoneRequired ? { phone: message } : {}),
        submit: message,
      });
    } finally {
      setSubmitting(false);
      placingOrderRef.current = false;
    }
  };

  // No outer form submit; payment handled by StripePaymentForm

  // Show spinner while profile/cart is loading or cartData has not been fetched yet.
  if (loading || cartIsLoading || !cartData) {
    return (
      <div
        className="min-h-screen flex items-center justify-center"
        style={{ background: "var(--background)" }}
      >
        <LoadingSpinner />
      </div>
    );
  }

  // Don't redirect if we're showing the review step with order details.
  // Use backend cart snapshot as source of truth for empty-cart redirect.
  if (
    cartData !== null &&
    cartData.items.length === 0 &&
    checkoutStep !== 3 &&
    !orderDetails
  ) {
    return null; // Will redirect
  }

  return (
    <div className="min-h-screen" style={{ background: "var(--background)" }}>
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        {/* Header */}
        <div className="mb-8">
          <h1
            className="text-3xl font-bold"
            style={{ color: "var(--foreground)" }}
          >
            Checkout
          </h1>
          <p
            className="mt-2"
            style={{ color: "var(--foreground)", opacity: 0.7 }}
          >
            Complete your order securely
          </p>
        </div>

        {/* Checkout Progress */}
        <CheckoutProgress
          currentStep={checkoutStep}
          steps={["Cart", "Shipping & Payment", "Review"]}
        />

        {checkoutStep === 2 ? (
          <div className="lg:grid lg:grid-cols-12 lg:gap-x-12 lg:items-start">
            {/* Shipping & Payment Forms (row 1 left on desktop) */}
            <div className="lg:col-span-8 lg:col-start-1 lg:row-start-1 space-y-8">
              {/* Shipping Address */}
              <div
                className="rounded-lg shadow-sm p-6"
                style={{
                  background: "var(--card-bg)",
                  border: "1px solid var(--sidebar-border)",
                }}
              >
                <h2
                  className="text-xl font-semibold mb-6"
                  style={{ color: "var(--foreground)" }}
                >
                  Shipping Address
                </h2>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                  <Input
                    label="First name *"
                    name="first_name"
                    value={shippingForm.first_name}
                    onChange={(e) =>
                      setShippingForm({
                        ...shippingForm,
                        first_name: e.target.value,
                      })
                    }
                    error={errors.first_name}
                    required
                    autoComplete="given-name"
                    fullWidth
                  />
                  <Input
                    label="Surname *"
                    name="surname"
                    value={shippingForm.surname}
                    onChange={(e) =>
                      setShippingForm({
                        ...shippingForm,
                        surname: e.target.value,
                      })
                    }
                    error={errors.surname}
                    required
                    autoComplete="family-name"
                    fullWidth
                  />
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mt-6">
                  <Input
                    label="Email Address *"
                    type="email"
                    value={shippingForm.email}
                    onChange={(e) =>
                      setShippingForm({
                        ...shippingForm,
                        email: e.target.value,
                      })
                    }
                    error={errors.email}
                    fullWidth
                  />
                  <Input
                    label="Phone Number *"
                    type="tel"
                    required
                    autoComplete="tel"
                    value={shippingForm.phone}
                    onChange={(e) =>
                      setShippingForm({
                        ...shippingForm,
                        phone: e.target.value,
                      })
                    }
                    error={errors.phone}
                    fullWidth
                  />
                </div>

                <div className="mt-6">
                  <Input
                    label="Address Line 1 *"
                    value={shippingForm.address_line}
                    onChange={(e) =>
                      setShippingForm({
                        ...shippingForm,
                        address_line: e.target.value,
                      })
                    }
                    error={errors.address_line}
                    fullWidth
                  />
                </div>

                <div className="mt-6">
                  <Input
                    label="Address Line 2"
                    value={shippingForm.address_line2}
                    onChange={(e) =>
                      setShippingForm({
                        ...shippingForm,
                        address_line2: e.target.value,
                      })
                    }
                    fullWidth
                  />
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mt-6">
                  <Input
                    label="City *"
                    value={shippingForm.city}
                    onChange={(e) =>
                      setShippingForm({ ...shippingForm, city: e.target.value })
                    }
                    error={errors.city}
                    fullWidth
                  />
                  <Input
                    label="Postal Code *"
                    value={shippingForm.postal_code}
                    onChange={(e) =>
                      setShippingForm({
                        ...shippingForm,
                        postal_code: e.target.value,
                      })
                    }
                    error={errors.postal_code}
                    fullWidth
                  />
                </div>

                <div className="mt-6">
                  <Textarea
                    label="Delivery Notes (Optional)"
                    value={shippingForm.notes}
                    onChange={(e) =>
                      setShippingForm({
                        ...shippingForm,
                        notes: e.target.value,
                      })
                    }
                    placeholder="Any special instructions for delivery..."
                    fullWidth
                  />
                </div>

                <div className="mt-6">
                  <label className="flex items-center space-x-2">
                    <input
                      type="checkbox"
                      checked={shippingForm.saveShippingInfo}
                      onChange={(e) =>
                        setShippingForm({
                          ...shippingForm,
                          saveShippingInfo: e.target.checked,
                        })
                      }
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <span
                      className="text-sm"
                      style={{ color: "var(--foreground)" }}
                    >
                      Save shipping information for future purchases
                    </span>
                  </label>
                </div>
              </div>

              {/* Billing Address */}
              <div
                className="rounded-lg shadow-sm p-6"
                style={{
                  background: "var(--card-bg)",
                  border: "1px solid var(--sidebar-border)",
                }}
              >
                <h2
                  className="text-xl font-semibold mb-2"
                  style={{ color: "var(--foreground)" }}
                >
                  Billing Address
                </h2>
                <p
                  className="text-sm mb-6"
                  style={{ color: "var(--muted-foreground)" }}
                >
                  Used for invoices and payment records.
                </p>

                <label className="flex items-start gap-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={shippingForm.bill_use_delivery_address}
                    onChange={(e) =>
                      setShippingForm({
                        ...shippingForm,
                        bill_use_delivery_address: e.target.checked,
                      })
                    }
                    className="mt-1 rounded border-[var(--sidebar-border)]"
                  />
                  <span
                    className="text-sm"
                    style={{ color: "var(--foreground)" }}
                  >
                    Use your delivery address as billing address
                  </span>
                </label>

                {!shippingForm.bill_use_delivery_address ? (
                  <div className="animate-billing-expand mt-6 pt-6 border-t border-[var(--sidebar-border)]">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                      <Input
                        label="Company name (optional)"
                        value={shippingForm.bill_company_name}
                        onChange={(e) =>
                          setShippingForm({
                            ...shippingForm,
                            bill_company_name: e.target.value,
                          })
                        }
                        placeholder="Company or organisation name"
                        fullWidth
                      />
                      <Input
                        label="Contact name (optional)"
                        value={shippingForm.bill_contact_name}
                        onChange={(e) =>
                          setShippingForm({
                            ...shippingForm,
                            bill_contact_name: e.target.value,
                          })
                        }
                        placeholder="Billing contact person"
                        fullWidth
                      />
                      <Input
                        label="Billing Address Line 1 *"
                        value={shippingForm.bill_address_line}
                        onChange={(e) =>
                          setShippingForm({
                            ...shippingForm,
                            bill_address_line: e.target.value,
                          })
                        }
                        error={errors.bill_address_line}
                        placeholder="Street address, P.O. box, etc."
                        required
                        fullWidth
                      />
                      <Input
                        label="Billing Address Line 2"
                        value={shippingForm.bill_address_line2}
                        onChange={(e) =>
                          setShippingForm({
                            ...shippingForm,
                            bill_address_line2: e.target.value,
                          })
                        }
                        error={errors.bill_address_line2}
                        placeholder="Apartment, suite, unit, building, floor, etc."
                        fullWidth
                      />
                      <Input
                        label="Billing City *"
                        value={shippingForm.bill_city}
                        onChange={(e) =>
                          setShippingForm({
                            ...shippingForm,
                            bill_city: e.target.value,
                          })
                        }
                        error={errors.bill_city}
                        placeholder="Enter billing city"
                        required
                        fullWidth
                      />
                      <Input
                        label="Billing Postal Code *"
                        value={shippingForm.bill_postal_code}
                        onChange={(e) =>
                          setShippingForm({
                            ...shippingForm,
                            bill_postal_code: e.target.value,
                          })
                        }
                        error={errors.bill_postal_code}
                        placeholder="Enter billing postal code"
                        required
                        fullWidth
                      />
                    </div>
                  </div>
                ) : null}
              </div>

              {!cartIsHomeDelivery ? (
                <ShipmentQuoteOptions
                  options={shipmentQuoteOptions}
                  selectedOptionId={resolvedPostShipmentQuote?.id ?? null}
                  onSelectOption={handleSelectShipmentQuote}
                  loading={shipmentQuoteLoading}
                  error={shipmentQuoteError}
                  assignmentMode={shipmentQuoteOptions.length === 1}
                />
              ) : null}

              {/* Validation Error for Shipping */}
              {errors.shipping && (
                <div
                  className="rounded-lg shadow-sm p-4"
                  style={{
                    background: "var(--destructive-bg)",
                    border: "1px solid var(--destructive-border)",
                  }}
                >
                  <p
                    className="text-sm"
                    style={{ color: "var(--destructive)" }}
                  >
                    {errors.shipping}
                  </p>
                </div>
              )}

              {/* Payment Information */}
              {/* <div
                className="rounded-lg shadow-sm p-6"
                style={{
                  background: "var(--card-bg)",
                  border: "1px solid var(--sidebar-border)",
                }}
              >
                <h2
                  className="text-xl font-semibold mb-6"
                  style={{ color: "var(--foreground)" }}
                >
                  Payment Information
                </h2>

                {clientSecret ? (
                  <StripeProvider clientSecret={clientSecret}>
                    <StripePaymentForm
                      onPaymentSuccess={handlePaymentSuccess}
                      onPaymentError={handlePaymentError}
                      totalAmount={displayTotal}
                      isProcessing={submitting}
                      onValidationRequired={validateShippingForm}
                      billingDetails={{
                        name: user?.name || "",
                        email: shippingForm.email,
                        phone: shippingForm.phone,
                        address: {
                          line1: shippingForm.address_line,
                          line2: shippingForm.address_line2,
                          city: shippingForm.city,
                          postal_code: shippingForm.postal_code,
                        },
                      }}
                    />
                  </StripeProvider>
                ) : (
                  <div className="flex items-center justify-center py-8">
                    <LoadingSpinner />
                    <span
                      className="ml-3"
                      style={{ color: "var(--foreground)" }}
                    >
                      Initializing secure payment...
                    </span>
                  </div>
                )}

                {errors.payment && (
                  <div
                    className="mt-4 p-3 rounded-md"
                    style={{
                      background: "var(--destructive-bg)",
                      border: "1px solid var(--destructive-border)",
                    }}
                  >
                    <p
                      className="text-sm"
                      style={{ color: "var(--destructive)" }}
                    >
                      {errors.payment}
                    </p>
                  </div>
                )}
              </div> */}

            </div>

            {/* Order Summary (row 1 right on desktop) */}
            <div className="mt-8 lg:mt-0 lg:col-span-4 lg:col-start-9 lg:row-start-1">
              <div
                className="rounded-lg shadow-sm"
                style={{
                  background: "var(--card-bg)",
                  border: "1px solid var(--sidebar-border)",
                }}
              >
                <div
                  className="px-6 py-4"
                  style={{ borderBottom: "1px solid var(--sidebar-border)" }}
                >
                  <h2
                    className="text-lg font-medium"
                    style={{ color: "var(--foreground)" }}
                  >
                    Order Summary
                  </h2>
                </div>

                <div className="p-6 space-y-4">
                  <OccasionPicker
                    compact
                    selected={cartHolidayEvent}
                    selectedOpen={cartData?.holiday_event_open ?? true}
                    isPost={!cartIsHomeDelivery}
                    onChanged={() => void fetchCartData()}
                  />

                  {/* Delivery Type Information */}
                  {!cartIsHomeDelivery && (
                    <div
                      className="p-3 rounded-md"
                      style={{
                        background: "var(--info-bg)",
                        border: "1px solid var(--info-border)",
                      }}
                    >
                      <div className="flex items-center">
                        <div className="flex-shrink-0">
                          <span className="text-lg mr-2">📦</span>
                        </div>
                        <div>
                          <h4
                            className="text-sm font-medium"
                            style={{ color: "var(--info-text)" }}
                          >
                            Post Delivery
                          </h4>
                        </div>
                      </div>
                    </div>
                  )}

                  {/* Delivery Fee Information */}
                  <DeliveryFeeInfo />

                  {/* Coupon Code */}
                  <div>
                    <label
                      htmlFor="coupon"
                      className="block text-sm font-medium mb-2"
                      style={{ color: "var(--foreground)" }}
                    >
                      Coupon Code
                    </label>
                    {appliedCoupon ? (
                      <div
                        className="flex items-center justify-between p-3 rounded-md"
                        style={{
                          background: "var(--success-bg)",
                          border: "1px solid var(--success-border)",
                        }}
                      >
                        <div className="flex items-center">
                          <svg
                            className="w-5 h-5 mr-2"
                            fill="currentColor"
                            viewBox="0 0 20 20"
                            style={{ color: "var(--success)" }}
                          >
                            <path
                              fillRule="evenodd"
                              d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z"
                              clipRule="evenodd"
                            />
                          </svg>
                          <span
                            className="text-sm font-medium"
                            style={{ color: "var(--success-text)" }}
                          >
                            {appliedCoupon} applied
                          </span>
                        </div>
                        <button
                          onClick={handleRemoveCoupon}
                          className="text-sm"
                          style={{ color: "var(--success)" }}
                          onMouseEnter={(e) => {
                            e.currentTarget.style.opacity = "0.8";
                          }}
                          onMouseLeave={(e) => {
                            e.currentTarget.style.opacity = "1";
                          }}
                        >
                          Remove
                        </button>
                      </div>
                    ) : (
                      <div className="flex">
                        <input
                          type="text"
                          id="coupon"
                          value={couponCode}
                          onChange={(e) => setCouponCode(e.target.value)}
                          placeholder="Enter coupon code"
                          className="flex-1 px-3 py-2 rounded-l-md focus:outline-none focus:ring-2 focus:border-transparent"
                          style={{
                            background: "var(--card-bg)",
                            color: "var(--foreground)",
                            border: "1px solid var(--sidebar-border)",
                          }}
                        />
                        <button
                          onClick={handleApplyCoupon}
                          className="px-4 py-2 rounded-r-md focus:outline-none focus:ring-2"
                          style={{
                            background: "var(--btn-primary)",
                            color: "var(--btn-primary-fg)",
                          }}
                          onMouseEnter={(e) => {
                            e.currentTarget.style.background =
                              "var(--btn-primary-hover)";
                          }}
                          onMouseLeave={(e) => {
                            e.currentTarget.style.background =
                              "var(--btn-primary)";
                          }}
                        >
                          Apply
                        </button>
                      </div>
                    )}
                  </div>

                  {/* Order Summary - mirror cart view */}
                  <div className="space-y-3">
                    <SubtotalDisplay subtotal={cartSubtotal} />
                    <HolidayFeeDisplay
                      event={cartHolidayEvent}
                      percent={cartHolidayPercent}
                      amount={cartHolidayFee}
                    />
                    <DeliveryFeeDisplay {...deliveryDisplayProps} />
                    <DiscountDisplay discount={cartDiscount} />
                    <PromoDiscountDisplay
                      promoDiscount={cartPromoDiscount}
                      freeUnits={cartPromoFreeUnits}
                      unitsToNextFree={cartPromoUnitsToNextFree}
                      label={cartData?.promo_label ?? null}
                    />
                    <TotalDisplay total={displayTotal} />
                  </div>

                  {/* Trust Signals */}
                  <div
                    className="pt-4"
                    style={{ borderTop: "1px solid var(--sidebar-border)" }}
                  >
                    <div
                      className="flex items-center space-x-4 text-sm"
                      style={{ color: "var(--foreground)", opacity: 0.7 }}
                    >
                      <div className="flex items-center">
                        <svg
                          className="w-4 h-4 mr-1"
                          fill="currentColor"
                          viewBox="0 0 20 20"
                        >
                          <path
                            fillRule="evenodd"
                            d="M5 9V7a5 5 0 0110 0v2a2 2 0 012 2v5a2 2 0 01-2 2H5a2 2 0 01-2-2v-5a2 2 0 012-2zm8-2v2H7V7a3 3 0 016 0z"
                            clipRule="evenodd"
                          />
                        </svg>
                        Secure checkout
                      </div>
                      <div className="flex items-center">
                        <svg
                          className="w-4 h-4 mr-1"
                          fill="currentColor"
                          viewBox="0 0 20 20"
                        >
                          <path
                            fillRule="evenodd"
                            d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z"
                            clipRule="evenodd"
                          />
                        </svg>
                        VAT included
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>

            {/* Place Order Button: on mobile renders after the order summary
                (source order); on desktop placed in row 2 under the shipping
                form column. */}
            <div className="mt-6 lg:col-span-8 lg:col-start-1 lg:row-start-2">
              <Button
                onClick={handlePlaceOrder}
                disabled={submitting}
                fullWidth
                style={{
                  background: "var(--btn-primary)",
                  color: "var(--btn-primary-fg)",
                  padding: "0.75rem 1.5rem",
                  fontSize: "1rem",
                  fontWeight: "600",
                }}
                onMouseEnter={(e) => {
                  if (!submitting) {
                    e.currentTarget.style.background = "var(--btn-primary-hover)";
                  }
                }}
                onMouseLeave={(e) => {
                  if (!submitting) {
                    e.currentTarget.style.background = "var(--btn-primary)";
                  }
                }}
              >
                {submitting ? "Placing Order..." : "Place Order"}
              </Button>
              {errors.submit && (
                <div
                  className="mt-4 p-3 rounded-md"
                  style={{
                    background: "var(--destructive-bg)",
                    border: "1px solid var(--destructive-border)",
                  }}
                >
                  <p
                    className="text-sm"
                    style={{ color: "var(--destructive)" }}
                  >
                    {errors.submit}
                  </p>
                </div>
              )}
            </div>
          </div>
        ) : checkoutStep === 3 && orderDetails ? (
          /* Review Section */
          <div className="max-w-6xl mx-auto space-y-8">
            {/* Success Message */}
            <div
              className="p-6 rounded-lg"
              style={{
                background: "var(--success-bg)",
                border: "1px solid var(--success-border)",
              }}
            >
              <div className="flex items-center">
                <div className="flex-shrink-0">
                  <svg
                    className="w-10 h-10"
                    fill="currentColor"
                    viewBox="0 0 20 20"
                    style={{ color: "var(--success)" }}
                  >
                    <path
                      fillRule="evenodd"
                      d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z"
                      clipRule="evenodd"
                    />
                  </svg>
                </div>
                <div className="ml-4">
                  <h3
                    className="text-2xl font-bold"
                    style={{ color: "var(--success-text)" }}
                  >
                    Order Placed Successfully!
                  </h3>
                  <p
                    className="mt-1 text-base"
                    style={{ color: "var(--success-text)", opacity: 0.9 }}
                  >
                    Thank you for your order #{orderDetails.id}. We&apos;ll send
                    you a confirmation email shortly.
                  </p>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
              {/* Main Content */}
              <div className="lg:col-span-2 space-y-6">
                {/* Order Items */}
                <div
                  className="rounded-lg shadow-sm overflow-hidden"
                  style={{
                    background: "var(--card-bg)",
                    border: "1px solid var(--sidebar-border)",
                  }}
                >
                  <div
                    className="px-6 py-4"
                    style={{ borderBottom: "1px solid var(--sidebar-border)" }}
                  >
                    <div className="flex items-center justify-between">
                      <h2
                        className="text-lg font-medium"
                        style={{ color: "var(--foreground)" }}
                      >
                        Order Items (
                        {orderDetails.total_items ||
                          orderDetails.items?.length ||
                          0}{" "}
                        items)
                      </h2>
                      <p
                        className="text-sm"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        Order #{orderDetails.id}
                      </p>
                    </div>
                  </div>
                  <div style={{ borderTop: "1px solid var(--sidebar-border)" }}>
                    {orderDetails.items?.map((item) => {
                      // Format price - ensure it's always formatted with 2 decimals
                      const productPrice =
                        item.product_price || item.product?.price || "0.00";
                      const totalPrice =
                        item.total_price ||
                        item.get_total_price ||
                        (
                          parseFloat(productPrice) *
                          parseFloat(item.quantity.toString())
                        ).toFixed(2);

                      // Ensure totalPrice is formatted correctly
                      const formattedTotalPrice =
                        typeof totalPrice === "string"
                          ? parseFloat(totalPrice).toFixed(2)
                          : Number(totalPrice).toFixed(2);

                      return (
                        <OrderReviewItem
                          key={item.id}
                          product={{
                            id: item.product?.id || item.id,
                            name:
                              item.product_name ||
                              item.product?.name ||
                              "Product",
                            price: productPrice,
                            image_url:
                              item.product_image_url ||
                              item.product?.image_url ||
                              null,
                            description: item.product?.description,
                          }}
                          quantity={parseFloat(item.quantity.toString())}
                          totalPrice={formattedTotalPrice}
                        />
                      );
                    })}
                  </div>
                </div>

                {/* Customer Information */}
                <div
                  className="rounded-lg shadow-sm p-6"
                  style={{
                    background: "var(--card-bg)",
                    border: "1px solid var(--sidebar-border)",
                  }}
                >
                  <h2
                    className="text-xl font-semibold mb-6"
                    style={{ color: "var(--foreground)" }}
                  >
                    Customer Information
                  </h2>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                    <div>
                      <p
                        className="text-sm font-medium mb-1"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        First name
                      </p>
                      <p
                        className="text-base"
                        style={{ color: "var(--foreground)" }}
                      >
                        {orderDetails.customer_first_name ||
                          orderDetails.customer?.first_name ||
                          ""}
                      </p>
                    </div>
                    <div>
                      <p
                        className="text-sm font-medium mb-1"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        Surname
                      </p>
                      <p
                        className="text-base"
                        style={{ color: "var(--foreground)" }}
                      >
                        {orderDetails.customer_surname ||
                          orderDetails.customer?.surname ||
                          ""}
                      </p>
                    </div>
                    <div>
                      <p
                        className="text-sm font-medium mb-1"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        Email
                      </p>
                      <p
                        className="text-base"
                        style={{ color: "var(--foreground)" }}
                      >
                        {orderDetails.shippingInfo?.email ||
                          orderDetails.customer?.email ||
                          ""}
                      </p>
                    </div>
                    <div>
                      <p
                        className="text-sm font-medium mb-1"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        Phone
                      </p>
                      <p
                        className="text-base"
                        style={{ color: "var(--foreground)" }}
                      >
                        {orderDetails.shippingInfo?.phone ||
                          orderDetails.customer_phone ||
                          ""}
                      </p>
                    </div>
                    <div>
                      <p
                        className="text-sm font-medium mb-1"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        Order Date
                      </p>
                      <p
                        className="text-base"
                        style={{ color: "var(--foreground)" }}
                      >
                        {orderDetails.order_date
                          ? new Date(
                              orderDetails.order_date
                            ).toLocaleDateString("en-GB", {
                              day: "numeric",
                              month: "long",
                              year: "numeric",
                            })
                          : new Date().toLocaleDateString()}
                      </p>
                    </div>
                  </div>
                </div>

                {/* Shipping Address */}
                <div
                  className="rounded-lg shadow-sm p-6"
                  style={{
                    background: "var(--card-bg)",
                    border: "1px solid var(--sidebar-border)",
                  }}
                >
                  <h2
                    className="text-xl font-semibold mb-6"
                    style={{ color: "var(--foreground)" }}
                  >
                    Delivery Address
                  </h2>
                  <div className="space-y-2">
                    <p
                      className="text-base"
                      style={{ color: "var(--foreground)" }}
                    >
                      {[
                        orderDetails.customer_first_name ||
                          orderDetails.customer?.first_name,
                        orderDetails.customer_surname ||
                          orderDetails.customer?.surname,
                      ]
                        .filter(Boolean)
                        .join(" ") ||
                        orderDetails.customer_name ||
                        orderDetails.customer?.name ||
                        ""}
                    </p>
                    <p
                      className="text-base"
                      style={{ color: "var(--foreground)" }}
                    >
                      {orderDetails.shippingInfo?.address_line ||
                        orderDetails.customer_address}
                      {orderDetails.shippingInfo?.address_line2 && (
                        <>
                          <br />
                          {orderDetails.shippingInfo.address_line2}
                        </>
                      )}
                    </p>
                    <p
                      className="text-base"
                      style={{ color: "var(--foreground)" }}
                    >
                      {orderDetails.shippingInfo?.city}
                      {orderDetails.shippingInfo?.postal_code &&
                        `, ${orderDetails.shippingInfo.postal_code}`}
                    </p>
                  </div>

                  {orderDetails.delivery_date && (
                    <div
                      className="mt-6 pt-6 border-t"
                      style={{ borderColor: "var(--sidebar-border)" }}
                    >
                      <p
                        className="text-sm font-medium mb-1"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        Estimated Delivery Date
                      </p>
                      <p
                        className="text-base"
                        style={{ color: "var(--foreground)" }}
                      >
                        {new Date(
                          orderDetails.delivery_date
                        ).toLocaleDateString("en-GB", {
                          day: "numeric",
                          month: "long",
                          year: "numeric",
                        })}
                      </p>
                    </div>
                  )}

                  {orderDetails.notes && (
                    <div
                      className="mt-6 pt-6 border-t"
                      style={{ borderColor: "var(--sidebar-border)" }}
                    >
                      <p
                        className="text-sm font-medium mb-1"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        Special Instructions
                      </p>
                      <p
                        className="text-base"
                        style={{ color: "var(--foreground)" }}
                      >
                        {orderDetails.notes}
                      </p>
                    </div>
                  )}
                </div>

                {/* Payment Information */}
                <div
                  className="rounded-lg shadow-sm p-6"
                  style={{
                    background: "var(--card-bg)",
                    border: "1px solid var(--sidebar-border)",
                  }}
                >
                  <h2
                    className="text-xl font-semibold mb-6"
                    style={{ color: "var(--foreground)" }}
                  >
                    Payment Information
                  </h2>
                  <div className="space-y-4">
                    <div className="flex items-center justify-between">
                      <p
                        className="text-sm font-medium"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        Payment Method
                      </p>
                      <div className="flex items-center gap-2">
                        <svg
                          className="w-5 h-5"
                          fill="currentColor"
                          viewBox="0 0 20 20"
                          style={{ color: "var(--primary)" }}
                        >
                          <path d="M4 4a2 2 0 00-2 2v1h16V6a2 2 0 00-2-2H4z" />
                          <path
                            fillRule="evenodd"
                            d="M18 9H2v5a2 2 0 002 2h12a2 2 0 002-2V9zM4 13a1 1 0 011-1h1a1 1 0 110 2H5a1 1 0 01-1-1zm5-1a1 1 0 100 2h1a1 1 0 100-2H9z"
                            clipRule="evenodd"
                          />
                        </svg>
                        <p
                          className="text-base font-medium"
                          style={{ color: "var(--foreground)" }}
                        >
                          Card Payment (Stripe)
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center justify-between">
                      <p
                        className="text-sm font-medium"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        Payment Status
                      </p>
                      <span
                        className="px-3 py-1 rounded-full text-sm font-medium"
                        style={{
                          background: "var(--success-bg)",
                          color: "var(--success-text)",
                        }}
                      >
                        ✓ Paid
                      </span>
                    </div>
                    <div className="flex items-center justify-between">
                      <p
                        className="text-sm font-medium"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        Payment Intent ID
                      </p>
                      <p
                        className="text-xs font-mono"
                        style={{ color: "var(--foreground)", opacity: 0.7 }}
                      >
                        {orderDetails.paymentIntent?.id?.substring(0, 20)}...
                      </p>
                    </div>
                  </div>
                </div>
              </div>

              {/* Sidebar - Order Summary & Actions */}
              <div className="lg:col-span-1">
                <div
                  className="rounded-lg shadow-sm p-6 sticky top-8"
                  style={{
                    background: "var(--card-bg)",
                    border: "1px solid var(--sidebar-border)",
                  }}
                >
                  <h2
                    className="text-lg font-semibold mb-6"
                    style={{ color: "var(--foreground)" }}
                  >
                    Order Summary
                  </h2>

                  <div className="space-y-4">
                    <DeliveryFeeInfo />
                    <div className="space-y-3">
                      <SubtotalDisplay subtotal={cartSubtotal} />
                      <DeliveryFeeDisplay {...deliveryDisplayProps} />
                      <DiscountDisplay discount={cartDiscount} />
                      <PromoDiscountDisplay
                        promoDiscount={cartPromoDiscount}
                        freeUnits={cartPromoFreeUnits}
                        label={cartData?.promo_label ?? null}
                      />
                      <TotalDisplay total={displayTotal} />
                    </div>
                  </div>

                  {/* Action Buttons */}
                  <div className="mt-6 space-y-3">
                    <Button onClick={() => router.push("/")} fullWidth>
                      Continue Shopping
                    </Button>

                    <Button
                      onClick={() => router.push("/orders")}
                      variant="outline"
                      fullWidth
                    >
                      View All Orders
                    </Button>

                    {orderDetails.invoice_link && (
                      <Button
                        onClick={() =>
                          window.open(orderDetails.invoice_link, "_blank")
                        }
                        variant="ghost"
                        fullWidth
                      >
                        Download Invoice
                      </Button>
                    )}
                  </div>

                  {/* Order Status */}
                  <div
                    className="mt-6 p-4 rounded-lg"
                    style={{ background: "var(--info-bg)" }}
                  >
                    <div className="flex items-center">
                      <div className="flex-shrink-0">
                        <span className="text-lg mr-2">
                          {orderDetails.status === "paid" ? "✅" : "⏳"}
                        </span>
                      </div>
                      <div>
                        <h4
                          className="text-sm font-medium"
                          style={{ color: "var(--info-text)" }}
                        >
                          Order Status:{" "}
                          {orderDetails.status
                            ? orderDetails.status.charAt(0).toUpperCase() +
                              orderDetails.status.slice(1)
                            : "Pending"}
                        </h4>
                        <p
                          className="text-sm mt-1"
                          style={{ color: "var(--info-text)", opacity: 0.8 }}
                        >
                          {orderDetails.status === "paid"
                            ? "Payment confirmed, preparing for delivery"
                            : "Your order is being processed"}
                        </p>
                      </div>
                    </div>
                  </div>

                  {/* Trust Signals */}
                  <div
                    className="mt-6 pt-6"
                    style={{ borderTop: "1px solid var(--sidebar-border)" }}
                  >
                    <div className="flex flex-col space-y-3 text-sm">
                      <div className="flex items-center">
                        <svg
                          className="w-4 h-4 mr-2"
                          fill="currentColor"
                          viewBox="0 0 20 20"
                          style={{ color: "var(--success)" }}
                        >
                          <path
                            fillRule="evenodd"
                            d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z"
                            clipRule="evenodd"
                          />
                        </svg>
                        <span
                          style={{ color: "var(--foreground)", opacity: 0.7 }}
                        >
                          Secure Payment
                        </span>
                      </div>
                      <div className="flex items-center">
                        <svg
                          className="w-4 h-4 mr-2"
                          fill="currentColor"
                          viewBox="0 0 20 20"
                          style={{ color: "var(--success)" }}
                        >
                          <path d="M2.003 5.884L10 9.882l7.997-3.998A2 2 0 0016 4H4a2 2 0 00-1.997 1.884z" />
                          <path d="M18 8.118l-8 4-8-4V14a2 2 0 002 2h12a2 2 0 002-2V8.118z" />
                        </svg>
                        <span
                          style={{ color: "var(--foreground)", opacity: 0.7 }}
                        >
                          Confirmation Email Sent
                        </span>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
