"""Tech-stack fingerprinting from already-fetched HTML + response headers (no extra requests)."""
import re

# name -> regexes searched in lowercased HTML (script srcs, inline config, meta, classes)
HTML_FP = {
    "Shopify": [r"cdn\.shopify\.com", r"myshopify\.com", r"shopify\.theme", r"window\.shopify\b", r"shopify-features"],
    "WooCommerce": [r"woocommerce", r"wp-content/plugins/woocommerce", r"wc-ajax"],
    "Magento": [r"mage/cookies", r"/static/version\d+/frontend/", r"magento_", r"x-magento", r"data-mage-init"],
    "BigCommerce": [r"cdn\d*\.bigcommerce\.com", r"bigcommerce\.com/s-", r"stencil-utils"],
    "Wix": [r"static\.parastorage\.com", r"wixstatic\.com", r"<meta name=\"generator\" content=\"wix\.com"],
    "Squarespace": [r"static1\.squarespace\.com", r"squarespace\.com", r"<!-- this is squarespace"],
    "Webflow": [r"assets\.website-files\.com", r"data-wf-site", r"webflow\.js", r"<meta content=\"webflow\""],
    "WordPress": [r"wp-content/", r"wp-includes/", r"<meta name=\"generator\" content=\"wordpress"],
    "Next.js": [r"/_next/static/", r"__next_data__", r"id=\"__next\""],
    "React": [r"react(?:\.production|-dom)", r"data-reactroot", r"__react", r"_reactrootcontainer"],
    "Google Analytics": [r"google-analytics\.com/(?:analytics|ga)\.js", r"googletagmanager\.com/gtag/js\?id=ua-",
                         r"gtag\(['\"]config['\"],\s*['\"]ua-", r"\bua-\d{4,10}-\d+"],
    "GA4": [r"gtag/js\?id=g-", r"gtag\(['\"]config['\"],\s*['\"]g-[a-z0-9]+"],
    "Google Tag Manager": [r"googletagmanager\.com/gtm\.js", r"\bgtm-[a-z0-9]{4,8}\b"],
    "Meta Pixel": [r"connect\.facebook\.net/[a-z_]+/fbevents\.js", r"fbq\(\s*['\"]init['\"]", r"facebook\.com/tr\?id="],
    "Hotjar": [r"static\.hotjar\.com", r"hotjar-\d+", r"\bhj\(['\"]"],
    "Razorpay": [r"checkout\.razorpay\.com", r"razorpay\.com/", r"\brazorpay\b"],
    "Cashfree": [r"sdk\.cashfree\.com", r"cashfree\.com/"],
    "Paytm": [r"securegw\.paytm\.in", r"paytm\.in/", r"paytmpayments\.com", r"checkout\.paytm"],
    "PhonePe": [r"phonepe\.com", r"mercury\.phonepe"],
    "Shiprocket": [r"shiprocket\.in", r"shiprocket\.co", r"shiprocketcheckout", r"fastrr"],
    "Klaviyo": [r"static\.klaviyo\.com", r"klaviyo\.com/onsite", r"_learnq"],
    "Interakt": [r"interakt\.ai", r"interakt\.shop", r"app\.interakt"],
    "Wati": [r"wati\.io", r"live-server-\d+\.wati"],
    "Gallabox": [r"gallabox\.com"],
    "WhatsApp Widget": [r"wa\.me/\d", r"api\.whatsapp\.com/send", r"whatsapp-chat", r"joinchat", r"getbutton\.io"],
    "Gorgias": [r"config\.gorgias\.chat", r"gorgias\.chat", r"gorgias\.io"],
    "Freshchat": [r"wchat\.freshchat\.com", r"freshchat\.com", r"freshworks\.com/widgets"],
    "Zoho": [r"salesiq\.zoho", r"zohopublic\.com", r"zoho\.com/", r"zsiqchat", r"zohocdn\.com"],
    "HubSpot": [r"js\.hs-scripts\.com", r"js\.hsforms\.net", r"hubspot\.com", r"hs-analytics", r"hbspt\.forms"],
    "Intercom": [r"widget\.intercom\.io", r"js\.intercomcdn\.com", r"intercomsettings"],
    "Judge.me": [r"judge\.me", r"judgeme", r"cdn\.judge\.me"],
    "Yotpo": [r"staticw2\.yotpo\.com", r"yotpo\.com", r"\byotpo\b"],
    "CleverTap": [r"clevertap", r"wzrkt\.com", r"wzrk"],
    "MoEngage": [r"moengage\.com", r"moe_data", r"\bmoengage\b"],
    "WebEngage": [r"webengage\.com", r"cdn\.webengage", r"\bwebengage\b", r"_weq"],
    "Cloudflare": [r"cdn-cgi/"],
    # influencer / creator / affiliate tooling = the brand already does (or wants) influencer marketing
    "Shopify Collabs": [r"collabs\.shopify\.com", r"shopify collabs"],
    "Wishlink": [r"wishlink\.com"],
    "Hypd": [r"hypd\.(?:store|in)\b"],
    "Winkl": [r"(?<![a-z0-9-])winkl\.(?:co|in)"],
    "Plixxo": [r"plixxo\.(?:com|in)"],
    "Grin": [r"(?<![a-z0-9-])grin\.co\b"],
    "Upfluence": [r"upfluence\.com"],
    "Refersion": [r"refersion"],
    "GoAffPro": [r"goaffpro"],
    "UpPromote": [r"uppromote", r"secomapp\.com/affiliate", r"secomapp-affiliate"],
    "Social Snowball": [r"socialsnowball", r"social-snowball", r"social snowball"],
    "Aspire": [r"aspireiq", r"(?<![a-z0-9-])aspire\.io\b"],
    "impact.com": [r"(?<![a-z0-9-])impact\.com\b", r"impactradius"],
    "Mavely": [r"mavely\.(?:com|app)"],
    "Klear": [r"(?<![a-z0-9-])klear\.com\b"],
}
INFLUENCER_TOOLS = {"Shopify Collabs", "Wishlink", "Hypd", "Winkl", "Plixxo", "Grin", "Upfluence", "Refersion",
                    "GoAffPro", "UpPromote", "Social Snowball", "Aspire", "impact.com", "Mavely", "Klear"}
HEADER_FP = {
    "Shopify": [("x-shopid", r"."), ("x-shopify-stage", r"."), ("server", r"shopify")],
    "Magento": [("x-magento-cache-debug", r"."), ("x-magento-tags", r".")],
    "Cloudflare": [("server", r"cloudflare"), ("cf-ray", r".")],
    "Next.js": [("x-powered-by", r"next\.js"), ("x-nextjs-cache", r".")],
    "WordPress": [("x-powered-by", r"wordpress"), ("link", r"wp-json")],
    "Wix": [("server", r"pepyaka"), ("x-wix-request-id", r".")],
    "Squarespace": [("server", r"squarespace")],
    "Webflow": [("x-wf-", r".")],
}
_COMPILED = {k: [re.compile(p) for p in v] for k, v in HTML_FP.items()}

PLATFORMS = [("Shopify", "shopify"), ("WooCommerce", "woocommerce"), ("Magento", "magento"),
             ("BigCommerce", "bigcommerce"), ("Wix", "wix"), ("Squarespace", "squarespace"),
             ("Webflow", "webflow"), ("WordPress", "wordpress")]
ECOM_PLATFORMS = {"shopify", "woocommerce", "magento", "bigcommerce"}
_CART_HINTS = re.compile(r"add[- _]to[- _]cart|/cart\b|/checkout\b|\bbuy now\b|add_to_cart|product-form", re.I)


def detect_tech(html, headers=None):
    """-> sorted list of technology names."""
    low = (html or "").lower()
    found = set()
    for name, pats in _COMPILED.items():
        if any(p.search(low) for p in pats):
            found.add(name)
    for k, v in (headers or {}).items():
        k = k.lower()
        for name, rules in HEADER_FP.items():
            for hk, pat in rules:
                if (k == hk or (hk.endswith("-") and k.startswith(hk))) and re.search(pat, str(v), re.I):
                    found.add(name)
    # React is implied by Next.js; Wordpress noise: "wordpress" only counts when platform signal is real
    if "Next.js" in found:
        found.add("React")
    return sorted(found)


def platform_of(tech, html=""):
    """Primary commerce/site platform ('custom' when it looks like a bespoke site)."""
    for name, key in PLATFORMS:
        if name in tech:
            return key
    return "custom" if tech or html else None


def has_ecommerce(tech, html=""):
    p = platform_of(tech)
    if p in ECOM_PLATFORMS:
        return True
    if any(t in tech for t in ("Razorpay", "Cashfree", "Shiprocket")):
        return True
    return bool(html and _CART_HINTS.search(html[:400_000]))


# ---- on-site influencer / creator / affiliate programme pages ----
_PAGE_PATH = re.compile(r"(?:^|/|-|_)(collab[a-z]*|influencers?|creators?|ambassadors?|affiliates?)(?:$|/|-|_|\.)", re.I)
_PAGE_TEXT = re.compile(r"become an? (?:brand )?(?:ambassador|influencer|creator|affiliate)|join our (?:creator|influencer|"
                        r"ambassador|affiliate)[a-z ]{0,12}(?:program|programme|community|club)|"
                        r"(?:influencer|creator|ambassador|affiliate) (?:program|programme)|collab with us|"
                        r"collaborate with us|work with us as a creator", re.I)


def influencer_page_signals(urls, links):
    """urls: fetched page URLs; links: [(href, link text)] from the homepage. -> sorted ["page:/ambassador", ...]
    No extra requests: only paths and anchor texts we already have."""
    from urllib.parse import urlsplit
    out = set()
    for u in list(urls) + [h for h, _ in links]:
        try:
            path = urlsplit(u).path
        except ValueError:
            continue
        m = _PAGE_PATH.search(path)
        if m:
            kw = m.group(1).lower()
            out.add("page:/" + ("collab" if kw.startswith("collab") else kw))
    for _, text in links:
        m = _PAGE_TEXT.search(text or "")
        if m:
            out.add("text:" + re.sub(r"\s+", " ", m.group(0).lower()))
    return sorted(out)
