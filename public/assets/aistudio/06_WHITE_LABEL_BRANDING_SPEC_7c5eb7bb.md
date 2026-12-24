# Per-School White-Label & Dynamic Branding Specification

## 1. Overview
Every school/institution on the platform operates under its own **White-Label Brand Identity**, resolved dynamically by subdomain (`{slug}.erpdomain.com`), custom mapped domain (`portal.alnoor-school.edu.ye`), or local Campus Edge node—without redeploying code or building separate mobile/web apps per school.

---

## 2. Per-School Branding Capabilities
- **Visual Assets (Stored in S3/MinIO or Local Edge Media Volume):**
  - `logo_light_url`: Primary school logo for light backgrounds (PNG/SVG/WebP).
  - `logo_dark_url`: Inverted/monochrome logo for dark mode or dark sidebars.
  - `favicon_url`: Browser tab icon (`32x32` / `64x64` PNG/ICO) + `apple_touch_icon_url` (`180x180` PNG for iOS/Android home-screen PWA).
  - `login_banner_url`: Custom campus hero image on the school's login and online admission pages.
  - `official_stamp_url` & `principal_signature_url`: Transparent PNGs embedded on official PDF Report Cards, Fee Receipts, and Transfer Certificates.
- **Theme Tokens (Injected as CSS Variables at Runtime):**
  - `primary_color` (e.g., `#1E40AF`), `secondary_color` (e.g., `#0F766E`), `accent_color` (e.g., `#D97706`), and `border_radius` (`sharp`, `rounded`, `pill`).
- **White-Label Domain & Identity:**
  - `custom_domain`: Optional CNAME domain (e.g., `erp.alnoor.edu.ye`) mapped directly to the school's `tenant_id`.
  - `brand_name_en` & `brand_name_ar`: Displayed in `<title>`, PWA manifest, email/SMS headers, and PDF letterheads.
  - `hide_platform_powered_by`: Boolean flag controlled by SaaS subscription tier to remove "Powered by [Platform]" footers for enterprise white-label schools.
  - `custom_css`: Optional sanitized CSS overrides for enterprise university/school portals.

---

## 3. Database Schema Extensions

### 3.1 Control Plane (`erp_control_plane`) — Pre-Login Resolution
Stored in the Control Plane so the login screen, `<title>`, favicon, and theme colors load **before** the user authenticates:

```sql
ALTER TABLE tenants
    ADD COLUMN custom_domain VARCHAR(255) UNIQUE,
    ADD COLUMN hide_platform_branding BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN branding_config JSONB NOT NULL DEFAULT '{
        "brand_name_en": null,
        "brand_name_ar": null,
        "logo_light_url": "/assets/default-school-logo.svg",
        "logo_dark_url": "/assets/default-school-logo-dark.svg",
        "favicon_url": "/assets/default-favicon.ico",
        "apple_touch_icon_url": "/assets/default-touch-icon.png",
        "login_banner_url": null,
        "primary_color": "#1E3A8A",
        "secondary_color": "#0D9488",
        "accent_color": "#D97706",
        "support_email": null,
        "support_phone": null
    }'::jsonb;

CREATE INDEX idx_tenants_custom_domain ON tenants(custom_domain) WHERE custom_domain IS NOT NULL;
```

### 3.2 Isolated School Tenant DB (`tenant_{school_id}`) — Campus & Print Letterheads
Allows multi-campus tenants to optionally override logos/letterheads per branch while inheriting the main school brand:

```sql
CREATE TABLE school_branding_settings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campus_id UUID UNIQUE REFERENCES campuses(id) ON DELETE CASCADE, -- NULL = Tenant-wide default
    brand_name_en VARCHAR(255) NOT NULL,
    brand_name_ar VARCHAR(255) NOT NULL,
    logo_light_url TEXT NOT NULL,
    logo_dark_url TEXT,
    favicon_url TEXT NOT NULL,
    apple_touch_icon_url TEXT,
    login_banner_url TEXT,
    official_stamp_url TEXT,
    principal_signature_url TEXT,
    primary_color VARCHAR(7) NOT NULL DEFAULT '#1E3A8A',
    secondary_color VARCHAR(7) NOT NULL DEFAULT '#0D9488',
    accent_color VARCHAR(7) NOT NULL DEFAULT '#D97706',
    report_header_en TEXT,
    report_header_ar TEXT,
    report_footer_en TEXT,
    report_footer_ar TEXT,
    hide_platform_branding BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## 4. API & Frontend Injection Flow
1. **Unauthenticated Bootstrap (`GET /api/v1/tenant/bootstrap`):**
   - Resolves tenant via `Host` header (matching either `{slug}.erpdomain.com` or `custom_domain`).
   - Returns `branding_config` immediately from Redis cache (`tenant:meta:{slug}`).
2. **Next.js Dynamic Metadata & CSS Variables:**
   - Server Component `generateMetadata()` sets `<title>`, `<link rel="icon" href={brand.favicon_url} />`, and `<link rel="apple-touch-icon" href={brand.apple_touch_icon_url} />` dynamically per request host.
   - Root `<html>` injects `--color-primary`, `--color-secondary`, and `--color-accent` inline CSS variables so Tailwind utility classes (`bg-primary`, `text-primary`) adapt instantaneously without FOUC (Flash of Unstyled Content).
3. **Dynamic PWA Manifest (`GET /manifest.webmanifest`):**
   - Generates a school-specific Progressive Web App manifest (`name`, `short_name`, `icons`, `theme_color`) so when parents/teachers tap **"Add to Home Screen"** on iOS or Android, the installed app icon and splash screen show **that specific school's logo and name**.
