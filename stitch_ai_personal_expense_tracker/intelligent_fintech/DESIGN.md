---
name: Intelligent FinTech
colors:
  surface: '#0f131d'
  surface-dim: '#0f131d'
  surface-bright: '#353944'
  surface-container-lowest: '#0a0e18'
  surface-container-low: '#171b26'
  surface-container: '#1c1f2a'
  surface-container-high: '#262a35'
  surface-container-highest: '#313540'
  on-surface: '#dfe2f1'
  on-surface-variant: '#c7c4d7'
  inverse-surface: '#dfe2f1'
  inverse-on-surface: '#2c303b'
  outline: '#908fa0'
  outline-variant: '#464554'
  surface-tint: '#c0c1ff'
  primary: '#c0c1ff'
  on-primary: '#1000a9'
  primary-container: '#8083ff'
  on-primary-container: '#0d0096'
  inverse-primary: '#494bd6'
  secondary: '#4edea3'
  on-secondary: '#003824'
  secondary-container: '#00a572'
  on-secondary-container: '#00311f'
  tertiary: '#ffb2b7'
  on-tertiary: '#67001b'
  tertiary-container: '#ff516a'
  on-tertiary-container: '#5b0017'
  error: '#ffb4ab'
  on-error: '#690005'
  error-container: '#93000a'
  on-error-container: '#ffdad6'
  primary-fixed: '#e1e0ff'
  primary-fixed-dim: '#c0c1ff'
  on-primary-fixed: '#07006c'
  on-primary-fixed-variant: '#2f2ebe'
  secondary-fixed: '#6ffbbe'
  secondary-fixed-dim: '#4edea3'
  on-secondary-fixed: '#002113'
  on-secondary-fixed-variant: '#005236'
  tertiary-fixed: '#ffdadb'
  tertiary-fixed-dim: '#ffb2b7'
  on-tertiary-fixed: '#40000d'
  on-tertiary-fixed-variant: '#92002a'
  background: '#0f131d'
  on-background: '#dfe2f1'
  surface-variant: '#313540'
typography:
  display-lg:
    fontFamily: Plus Jakarta Sans
    fontSize: 40px
    fontWeight: '700'
    lineHeight: 48px
    letterSpacing: -0.02em
  display-lg-mobile:
    fontFamily: Plus Jakarta Sans
    fontSize: 32px
    fontWeight: '700'
    lineHeight: 40px
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: Plus Jakarta Sans
    fontSize: 28px
    fontWeight: '600'
    lineHeight: 36px
    letterSpacing: -0.015em
  headline-md:
    fontFamily: Plus Jakarta Sans
    fontSize: 22px
    fontWeight: '600'
    lineHeight: 28px
    letterSpacing: -0.01em
  headline-sm:
    fontFamily: Plus Jakarta Sans
    fontSize: 18px
    fontWeight: '600'
    lineHeight: 24px
  body-lg:
    fontFamily: Inter
    fontSize: 16px
    fontWeight: '400'
    lineHeight: 24px
  body-md:
    fontFamily: Inter
    fontSize: 14px
    fontWeight: '400'
    lineHeight: 20px
  body-sm:
    fontFamily: Inter
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 16px
  label-lg:
    fontFamily: Inter
    fontSize: 14px
    fontWeight: '600'
    lineHeight: 20px
    letterSpacing: 0.01em
  label-md:
    fontFamily: Inter
    fontSize: 12px
    fontWeight: '600'
    lineHeight: 16px
    letterSpacing: 0.02em
  label-sm:
    fontFamily: Inter
    fontSize: 10px
    fontWeight: '700'
    lineHeight: 14px
    letterSpacing: 0.04em
  currency-display:
    fontFamily: Plus Jakarta Sans
    fontSize: 36px
    fontWeight: '700'
    lineHeight: 44px
    letterSpacing: -0.03em
  currency-stat:
    fontFamily: Inter
    fontSize: 18px
    fontWeight: '600'
    lineHeight: 24px
    letterSpacing: -0.01em
rounded:
  sm: 0.25rem
  DEFAULT: 0.5rem
  md: 0.75rem
  lg: 1rem
  xl: 1.5rem
  full: 9999px
spacing:
  gutter: 1rem
  margin: 1rem
  space-xs: 0.25rem
  space-sm: 0.5rem
  space-md: 1rem
  space-lg: 1.5rem
  space-xl: 2rem
---

## Brand & Style
The design system reflects a premium, data-dense, yet effortlessly legible personal wealth platform. It merges the surgical precision and productivity speed of developer tools (Linear) with the polished, ambient luxury of modern neo-banking (Revolut, Apple Wallet).

### Target Audience & Emotional Response
Engineered for modern professionals, active investors, and digital natives who demand immediate clarity over their personal runway and spending behavior. The interface must evoke:
- **Absolute Trust & Precision:** Numerical data, metrics, and timestamps feel authoritative and immutable.
- **Autonomous Intelligence:** AI-driven financial insights, predictive categorization, and automated alerts feel perceptive rather than intrusive.
- **Effortless Control:** High-contrast visual hierarchies minimize cognitive friction when logging cash flows or reviewing complex monthly burn rates.

### Design Aesthetic
A refined dark-mode-first aesthetic anchored by deep midnight navy tones, high-precision micro-borders (`1px` translucent strokes), subtle tonal depth, and glowing radial accents around AI touchpoints. The system balances ultra-crisp typography with pill-shaped data tags and contoured modular cards.

## Colors

The palette relies on a disciplined dark substrate where semantic neon hues serve functional, communicative roles rather than decorative excess.

### Palette Architecture
- **Canvas Base (`#0B0F19`):** Deep midnight void ensuring zero-glare, OLED power savings, and dramatic contrast.
- **Surface Elevation:**
  - *Surface Low (`#131B2E`):* Primary structural containers, modular balance cards, and scrollable panes.
  - *Surface Mid (`#1E293B`):* Interactive tiles, quick-action sheets, and popovers.
  - *Surface High (`#334155`):* Elevated chips, active states, and focused segment controls.
- **Primary / AI Intelligence (`#6366F1` & `#8B5CF6`):** Electric indigo-to-violet spectrum reserved for generative summaries, automated categorization, predictive forecasting, and machine learning triggers.
- **Secondary / Inflow & Wealth Growth (`#10B981`):** Crisp emerald green signaling credits, income, high savings velocity, and positive budget deltas.
- **Tertiary / Outflow & Burn (`#F43F5E`):** Warm coral-rose denoting debits, subscription renewals, budget caps, and alert states without inducing panic.
- **Text & Visual Tiers:**
  - *Text Primary (`#F8FAFC`):* Absolute foreground for key financial balances and primary headings.
  - *Text Secondary (`#94A3B8`):* Subheadings, category descriptors, and inactive metadata.
  - *Text Muted (`#64748B`):* Timestamps, secondary labels, and currency notation affixes.
  - *Border Subtle (`rgba(255, 255, 255, 0.08)`):* Universal hairline border for card edge definition.
  - *Border Focused (`rgba(99, 102, 241, 0.4)`):* Subtle neon halo for active focus states.

## Typography

The type scale combines **Plus Jakarta Sans** for expressive, geometric, and trustworthy titles with **Inter** for dense transactional tables, data visualization scales, and body copy.

### Numeric & Currency Formatting Guidelines
- **Tabular Figures:** Always apply `font-variant-numeric: tabular-nums` or `tnum` to all numeric displays, transaction amounts, and date stamps to prevent horizontal jitter during real-time balance streams.
- **Currency Glyph Treatment:** The Indian Rupee symbol (`₹`) matches the weight of its accompanying integer. In large display balances, scale the currency glyph slightly down (approx. 80% of font size) with a `margin-right: 2px` offset for optical balance.
- **Indian Number System:** When formatting amounts exceeding thousands, adhere to the standard subcontinental breakdown (`₹1,00,000` for Lakhs, `₹1,00,00,000` for Crores) within data summaries, using localized compact notation (e.g., `₹1.25L` or `₹2.4Cr`) in constrained mobile viewports.

## Layout & Spacing

A compact, fluid layout system tailored for modern handheld form factors with adaptive expansion for responsive web sheets.

### Grid & Canvas Rhythm
- **Mobile Foundation:** Fluid single-column architecture with an outer screen margin of `16px` (`1rem`) and universal component stacking gap of `12px` to `16px`.
- **Vertical Rhythm:** Strict 4px/8px layout grid. Elements, padding, and gaps scale systematically (`4px`, `8px`, `12px`, `16px`, `24px`, `32px`).
- **Safe Zone Anchors:** Sticky top app-bars accommodate device notches with a blur overlay (`padding-top: max(env(safe-area-inset-top), 16px)`). Bottom navigation and primary action buttons float with clear clearance from the home indicator (`padding-bottom: max(env(safe-area-inset-bottom), 16px)`).
- **Breakpoint Logic:**
  - *Mobile (< 640px):* Full-width cards, edge-padded horizontal carousels with snap points for category chips and card stacks.
  - *Tablet / Wide (>= 640px):* 2 to 4-column balanced grid with a central pinned width (`max-w-md` for mobile mock-frames or `max-w-4xl` for responsive dashboards) with `24px` margins.

## Elevation & Depth

Visual depth is achieved through layered structural dark tones, precise micro-borders, and targeted luminosity rather than muddy, high-spread drop shadows.

### Depth Hierarchy
1. **Canvas (Level 0):** Background foundation (`#0B0F19`). Completely flat, pure dark navy slate.
2. **Resting Cards & Modules (Level 1):** Solid `#131B2E` with a hairline stroke: `border: 1px solid rgba(255, 255, 255, 0.07)`. No drop shadow; separation occurs strictly via surface contrast.
3. **Interactive & Hoverable Elements (Level 2):** Elevated to `#1E293B` with `border: 1px solid rgba(255, 255, 255, 0.12)` accompanied by an ultra-diffused ambient shadow: `box-shadow: 0 8px 24px -6px rgba(0, 0, 0, 0.45)`.
4. **AI Highlight & Insight Banners:** Distinct glassmorphism surface:
   - `background: linear-gradient(135deg, rgba(99, 102, 241, 0.12) 0%, rgba(139, 92, 246, 0.05) 100%)`
   - `backdrop-filter: blur(16px)`
   - `border: 1px solid rgba(99, 102, 241, 0.3)`
   - `box-shadow: 0 10px 30px -10px rgba(99, 102, 241, 0.25)`
5. **Modals, Drawers & Action Sheets (Level 3):** Highest surface tone (`#1E293B`) layered over a `rgba(11, 15, 25, 0.75)` backdrop blur (`12px` blur radius), rimmed with `border-t: 1px solid rgba(255, 255, 255, 0.15)`.

## Shapes

The design system uses a calibrated corner progression that shifts from soft container shells to ultra-smooth interactive pills.

### Geometry Hierarchy
- **Master Cards & Sheets:** Range strictly from `16px` to `24px` (`rounded-lg` to `rounded-xl`). Balance overviews and transaction summary cards default to `20px` to mirror physical card hardware.
- **Controls & Input Fields:** Standardized at `12px` to `16px` (`rounded-lg`), ensuring tap-target friendliness while preserving a modern silhouette.
- **Chips, Badges & AI Prompts:** Fully pill-shaped (`rounded-full` / `9999px`) to immediately separate categorized metadata and dynamic triggers from structural bounding boxes.
- **Micro-Indicators:** `4px` corner radii on progress bar tracks, balance delta indicators, and nested chart tooltips.

## Components

### Buttons
- **Primary Action (CTA):** High-contrast violet-indigo gradient fill (`#6366F1` to `#4F46E5`), full height (`48px` to `52px` on mobile), font weight `600`, text `#FFFFFF`. On touch/active: slight scale down (`0.98`) with localized glow.
- **Secondary / Ghost:** Transparent base with hairline boundary (`rgba(255, 255, 255, 0.1)`), hovering to `#1E293B`.
- **Destructive:** Soft coral tint fill (`rgba(244, 63, 94, 0.12)`), text `#F43F5E`, border `rgba(244, 63, 94, 0.25)`.

### Chips & Badges
- **Status / Category Chips:** Pill-shaped (`rounded-full`), height `28px` to `32px`, `padding: 4px 12px`.
- **Credit / Inflow Variant:** Tinted emerald background (`rgba(16, 185, 129, 0.12)`), emerald text (`#10B981`), optional leading dot or up-right arrow.
- **Debit / Outflow Variant:** Tinted coral background (`rgba(244, 63, 94, 0.12)`), coral text (`#F43F5E`), optional down-left arrow.
- **AI Tag Variant:** Electric indigo tint (`rgba(99, 102, 241, 0.15)`), text `#A5B4FC`, paired with an 8-point sparkle micro-icon.

### Cards & Financial Containers
- **Main Balance Card:** Gradient mesh underlying deep `#131B2E`, framed with a `1px` subtle rim border (`rgba(255, 255, 255, 0.08)`). Prominently showcases the net total using `currency-display` typography, followed by dual inline pills for monthly credit and debit summaries.
- **AI Smart Insight Card:** Dynamic border with a subtle gradient (`#6366F1` to `#8B5CF6`). Contains conversational micro-copy (e.g., *"Dining out is up 18% this week. Suggested food cap: ₹4,500"*), accompanied by a one-tap action chip.

### Transaction List Items
- **Structure:** Edge-to-edge touch target within an elevated list container.
- **Icon Container:** `40px` rounded square (`rounded-lg`), dark slate background (`#1E293B`) housing high-contrast monochrome category glyphs.
- **Left Content:** Primary vendor/payee name (`body-md`, semi-bold) stacked above timestamp and AI category (`body-sm`, text-secondary).
- **Right Content:** Numerical cost formatted with tabular digits (`currency-stat`), prefixed with dynamic signs and semantic colors (`+ ₹12,450` in `#10B981` or `- ₹850` in `#F8FAFC`).

### Input Fields
- **Background:** `#131B2E` with an inner inset feel.
- **Border:** `1px` subtle stroke (`rgba(255, 255, 255, 0.1)`), transitioning to `rgba(99, 102, 241, 0.8)` with an ambient indigo outer ring (`0 0 0 3px rgba(99, 102, 241, 0.2)`) on focus.
- **Currency Quick-Log Input:** Minimalist layout featuring oversized centered tabular numerals with an auto-anchored `₹` prefix and subtle bottom underline bar instead of a full border box.

### Quick Segmented Controls
- Segment bar in `#131B2E` pill container with internal padding of `4px`.
- Active segment glides with a smooth spring transition, highlighted in `#1E293B` with a sharp `1px` border stroke and crisp white text.