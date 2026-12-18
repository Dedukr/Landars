// Learn more: https://github.com/testing-library/jest-dom
import "@testing-library/jest-dom";

// Mock window.matchMedia
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: jest.fn().mockImplementation((query) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: jest.fn(), // deprecated
    removeListener: jest.fn(), // deprecated
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
    dispatchEvent: jest.fn(),
  })),
});

// Mock IntersectionObserver
global.IntersectionObserver = class IntersectionObserver {
  constructor() {}
  disconnect() {}
  observe() {}
  takeRecords() {
    return [];
  }
  unobserve() {}
};

// ── i18n ────────────────────────────────────────────────────────────────────
// Components read their text through next-intl. Instead of wrapping every render in a
// provider, the hooks are served from the real English catalogue, so tests see the
// same strings as /en. A missing key throws, which makes every component test also a
// check that the keys it uses exist.
jest.mock("next-intl", () => {
  const actual = jest.requireActual("next-intl");
  const messages = jest.requireActual("./messages/en.json");
  const timeZone = "Europe/London";
  const onError = (error) => {
    throw error;
  };
  // One translator per namespace, like the real hook: components list `t` in effect
  // and callback dependencies, so a new function each render would re-run them forever.
  const translators = new Map();
  const formatter = actual.createFormatter({ locale: "en", timeZone });
  return {
    ...actual,
    useLocale: () => "en",
    useMessages: () => messages,
    useTimeZone: () => timeZone,
    useFormatter: () => formatter,
    useTranslations: (namespace) => {
      const key = namespace ?? "";
      if (!translators.has(key)) {
        translators.set(
          key,
          actual.createTranslator({ locale: "en", messages, namespace, timeZone, onError })
        );
      }
      return translators.get(key);
    },
    NextIntlClientProvider: ({ children }) => children,
  };
});

// The locale-aware Link / router / pathname behave like next/link and next/navigation
// on the English site without a prefix, so tests keep mocking next/navigation as before
// (looked up at call time, so a test file's own jest.mock("next/navigation") applies).
jest.mock("@/i18n/navigation", () => {
  const React = jest.requireActual("react");
  const hrefPath = (href) => (typeof href === "string" ? href : href?.pathname ?? "/");
  return {
    Link: React.forwardRef(function MockLocaleLink(props, ref) {
      const NextLink = require("next/link").default;
      return React.createElement(NextLink, { ...props, ref });
    }),
    useRouter: (...args) => require("next/navigation").useRouter(...args),
    usePathname: (...args) => require("next/navigation").usePathname(...args),
    redirect: (href) => require("next/navigation").redirect(hrefPath(href)),
    permanentRedirect: (href) => require("next/navigation").permanentRedirect(hrefPath(href)),
    getPathname: ({ href }) => hrefPath(href),
  };
});
