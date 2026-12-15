---
name: Kinetic Horizon
colors:
  surface: '#faf8ff'
  surface-dim: '#d4d9ef'
  surface-bright: '#faf8ff'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#f2f3ff'
  surface-container: '#eaedff'
  surface-container-high: '#e2e7fd'
  surface-container-highest: '#dde2f7'
  on-surface: '#151b2b'
  on-surface-variant: '#434656'
  inverse-surface: '#2a3040'
  inverse-on-surface: '#eef0ff'
  outline: '#747688'
  outline-variant: '#c4c5d9'
  surface-tint: '#094af0'
  primary: '#0041dc'
  on-primary: '#ffffff'
  primary-container: '#2a5bff'
  on-primary-container: '#eeeeff'
  inverse-primary: '#b8c4ff'
  secondary: '#712ae2'
  on-secondary: '#ffffff'
  secondary-container: '#8a4cfc'
  on-secondary-container: '#fffbff'
  tertiary: '#a41f00'
  on-tertiary: '#ffffff'
  tertiary-container: '#ca3513'
  on-tertiary-container: '#ffebe7'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#dde1ff'
  primary-fixed-dim: '#b8c4ff'
  on-primary-fixed: '#001354'
  on-primary-fixed-variant: '#0036bb'
  secondary-fixed: '#eaddff'
  secondary-fixed-dim: '#d2bbff'
  on-secondary-fixed: '#25005a'
  on-secondary-fixed-variant: '#5a00c6'
  tertiary-fixed: '#ffdad2'
  tertiary-fixed-dim: '#ffb4a3'
  on-tertiary-fixed: '#3d0600'
  on-tertiary-fixed-variant: '#8c1900'
  background: '#faf8ff'
  on-background: '#151b2b'
  surface-variant: '#dde2f7'
typography:
  display-lg:
    fontFamily: Plus Jakarta Sans
    fontSize: 48px
    fontWeight: '800'
    lineHeight: 56px
    letterSpacing: -0.03em
  display-lg-mobile:
    fontFamily: Plus Jakarta Sans
    fontSize: 36px
    fontWeight: '800'
    lineHeight: 44px
    letterSpacing: -0.025em
  display-sm:
    fontFamily: Plus Jakarta Sans
    fontSize: 32px
    fontWeight: '700'
    lineHeight: 40px
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: Plus Jakarta Sans
    fontSize: 24px
    fontWeight: '700'
    lineHeight: 32px
    letterSpacing: -0.02em
  headline-sm:
    fontFamily: Plus Jakarta Sans
    fontSize: 20px
    fontWeight: '600'
    lineHeight: 28px
    letterSpacing: -0.015em
  title-md:
    fontFamily: Plus Jakarta Sans
    fontSize: 16px
    fontWeight: '600'
    lineHeight: 24px
    letterSpacing: -0.01em
  body-lg:
    fontFamily: Plus Jakarta Sans
    fontSize: 16px
    fontWeight: '400'
    lineHeight: 26px
    letterSpacing: -0.005em
  body-md:
    fontFamily: Plus Jakarta Sans
    fontSize: 14px
    fontWeight: '400'
    lineHeight: 22px
    letterSpacing: 0em
  body-sm:
    fontFamily: Plus Jakarta Sans
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 18px
    letterSpacing: 0.005em
  label-lg:
    fontFamily: Plus Jakarta Sans
    fontSize: 14px
    fontWeight: '600'
    lineHeight: 20px
    letterSpacing: 0.01em
  label-md:
    fontFamily: Plus Jakarta Sans
    fontSize: 12px
    fontWeight: '600'
    lineHeight: 16px
    letterSpacing: 0.02em
  label-caps:
    fontFamily: Plus Jakarta Sans
    fontSize: 11px
    fontWeight: '700'
    lineHeight: 14px
    letterSpacing: 0.06em
rounded:
  sm: 0.25rem
  DEFAULT: 0.5rem
  md: 0.75rem
  lg: 1rem
  xl: 1.5rem
  full: 9999px
spacing:
  gutter: 1.5rem
  gutter-sm: 1rem
  margin: 2rem
  margin-sm: 1rem
  space-xs: 0.25rem
  space-sm: 0.5rem
  space-md: 1rem
  space-lg: 1.5rem
  space-xl: 2.5rem
---

## Brand & Style

The design system projects clarity, financial agency, and forward momentum. It is engineered for modern consumer fintech, neobanking, and intelligent wealth management. The aesthetic rejects the sterile austerity of legacy banking and the aggressive noise of speculative crypto, choosing instead an inviting, luminous, and premium clarity.

The visual style blends **Corporate Modern** with **Soft Ambient Glassmorphism**. Layouts are structured through high-order modular cards, soft-cast dimensional lighting, micro-translucencies, and vibrant chromatic gradients. The design communicates absolute security while maintaining an approachable, energetic cadence. Every view balances disciplined data density with generous breathing room.

## Colors

The palette establishes an assertive digital blue foundation paired with dynamic energy accents and rich, deep dark-slate substrates.

### Palette Architecture
- **Primary (`#2A5BFF` - Electric Cobalt):** Core actions, focal transaction indicators, active brand states, and key navigational pivots.
- **Secondary (`#7C3AED` - Royal Violet):** Analytical data streams, premium features, wealth tiers, and smooth multi-stop gradient blends paired with Cobalt.
- **Tertiary (`#FF5A36` - Solar Coral):** High-priority alerts, promotional actions, expenditure indicators, and focal calls-to-action.
- **Support Accent (`#10B981` - Emerald Mint):** Yield metrics, positive portfolio growth, verified states, and successful executions.
- **Neutral (`#0D1322` - Midnight Slate):** Grounding neutral for deep dark-mode bases, typography foundations, and structural framing.

### Surface Tiers & Dual-Mode Mapping
- **Light Mode:**
  - Base canvas: `#F8FAFC`
  - Card layer 01: `#FFFFFF`
  - Card layer 02 (elevated/nested): `#F1F5F9`
  - Subtle borders: `#E2E8F0` (with occasional 8% opacity overlay)
- **Dark Mode:**
  - Base canvas: `#090D16` (deep obsidian navy)
  - Card layer 01: `#0D1322` (slate container)
  - Card layer 02: `#172033` (elevated interaction card)
  - Subtle borders: `rgba(255, 255, 255, 0.08)`

### Gradient Applications
Use vibrant soft gradients sparingly for high-impact surfaces such as debit/credit cards, balance summaries, and active primary buttons:
- **Luminous Cobalt-Violet:** Linear 135deg from `#2A5BFF` to `#7C3AED`.
- **Solar Energy:** Linear 135deg from `#FF5A36` to `#FF8A48`.
- **Growth Aura:** Subtle radial blurs using `#10B981` at 12% opacity behind portfolio performance graphs.

## Typography

Typography relies uniformly on **Plus Jakarta Sans**, utilizing its geometric clarity, tall x-height, and open counters to optimize numerical scannability and financial transparency.

### Scale Rules & Styling
- **Numerical Financial Displays (`display-lg`, `display-sm`):** Leverage tabular figures (`tnum`) across all monetary outputs to eliminate jitter during real-time value updates.
- **Hierarchy Separation:** Metric labels set directly above financial balances must use `label-caps` in uppercase, styled in low-contrast secondary neutral to prioritize balance legibility.
- **Weights:** Keep primary headers bold (`700`/`800`) to anchor scanning paths. Body text must remain regular (`400`) to prevent visual friction within dense transaction feeds.

## Layout & Spacing

The layout is built on a responsive 12-column modular grid designed around stacked and side-by-side card modules.

### Grid & Breakpoints
- **Desktop (1024px+):** 12-column fluid grid, `margin: 2rem`, `gutter: 1.5rem`. Max layout container width of `1280px`. Left-rail navigation fixed at `260px`.
- **Tablet (768px - 1023px):** 8-column grid, `margin: 1.5rem`, `gutter: 1rem`. Modular cards collapse into two-column blocks.
- **Mobile (< 768px):** 4-column grid, `margin: 1rem`, `gutter-sm: 1rem`. Cards collapse into single-column vertical stacks.

### Rhythm
Components follow an 8pt base grid with a 4pt micro-step for compact metadata. Outer card padding consistently scales from `space-md` (16px) on mobile viewports to `space-lg` (24px) on desktop viewports. Internal data clusters maintain `space-sm` (8px) gaps.

## Elevation & Depth

Visual depth is achieved through ambient, chromatic-tinted shadows, hairline perimeter borders, and soft glass backdrops rather than muddy drop shadows.

### Elevation Hierarchy
- **Level 0 (Base Canvas):** Flat `#F8FAFC` (Light) / `#090D16` (Dark).
- **Level 1 (Default Modular Cards):** 
  - Light Mode: `box-shadow: 0 4px 20px -2px rgba(13, 19, 34, 0.04), 0 2px 6px -1px rgba(13, 19, 34, 0.02);` bordered with `1px solid rgba(226, 232, 240, 0.8)`.
  - Dark Mode: `box-shadow: 0 8px 32px -4px rgba(0, 0, 0, 0.4);` bordered with `1px solid rgba(255, 255, 255, 0.06)`.
- **Level 2 (Hovered Cards & Dropdowns):**
  - Light Mode: `box-shadow: 0 12px 32px -4px rgba(42, 91, 255, 0.08), 0 4px 12px -2px rgba(13, 19, 34, 0.04);`
  - Dark Mode: `box-shadow: 0 16px 40px -6px rgba(0, 0, 0, 0.6), 0 0 0 1px rgba(255, 255, 255, 0.1);`
- **Level 3 (Modals & Bottom Sheets):** 
  - Backdrop blur of `16px` (`rgba(9, 13, 22, 0.4)` light, `rgba(0, 0, 0, 0.7)` dark).
  - Floating container shadow: `0 24px 48px -12px rgba(13, 19, 34, 0.18)`.
- **Glass Accents (Translucent Panels):**
  - Background: `rgba(255, 255, 255, 0.75)` (Light) / `rgba(13, 19, 34, 0.7)` (Dark) with `backdrop-filter: blur(12px)`.

## Shapes

The design system uses deliberate curvature that balances softness with structure. Standard container corners use `16px` (`rounded-lg`), while outer card shells and hero modules step up to `24px` (`rounded-xl`). 

Interactive touchpoints—such as action chips, category badges, avatars, and secondary pill buttons—use fully rounded geometry (`rounded-full` / `9999px`) to emphasize fluidity and tactile friendliness.

## Components

### Buttons
- **Primary:** Filled with the vibrant Cobalt-Violet gradient or solid `#2A5BFF`. Text is white `label-lg`. Height is `48px`, padding is `0 24px`, border-radius is `14px`. On hover, apply an ambient glow: `box-shadow: 0 8px 24px -4px rgba(42, 91, 255, 0.35)`.
- **Secondary (Pill Form):** White surface (Light) or `#172033` (Dark), `1px` subtle outline, text in Midnight Slate or white, border-radius `9999px`. Height is `40px`.
- **Tertiary / Ghost:** No fill or border. Primary color text, slight background fill (`rgba(42, 91, 255, 0.06)`) on hover.

### Chips & Badges (Pills)
- **Status Badges:** `height: 28px`, `border-radius: 9999px`, padding `0 12px`.
  - **Positive:** Emerald tint background (`rgba(16, 185, 129, 0.12)`), solid `#059669` text (Light) / `#34D399` text (Dark).
  - **Attention/Expense:** Coral tint background (`rgba(255, 90, 54, 0.12)`), solid `#E03E1A` text (Light) / `#FF7A5C` text (Dark).
- **Filter Chips:** Pill-shaped with `1px` border. Active state features solid `#0D1322` fill with white text (Light) or `#FFFFFF` fill with dark text (Dark).

### Modular Cards
- Structural base for all features. Corner radius is `20px` to `24px`. Padding is `24px`.
- Every card possesses an inner content grid separating the card header (title + trailing action/menu) from the central data metric and bottom footer trend indicator.

### Input Fields
- Height `48px`, radius `12px`. Light mode uses `#FFFFFF` fill with `1px solid #E2E8F0`. Dark mode uses `#131B2E` with `1px solid rgba(255, 255, 255, 0.08)`.
- Active focus state: `1px solid #2A5BFF`, accompanied by a `0 0 0 3px rgba(42, 91, 255, 0.15)` focus ring.

### Lists & Transaction Feeds
- Row items inside card modules are separated by an invisible boundary or hairline divider (`rgba(226, 232, 240, 0.5)`).
- Left slot: `40px` circular category avatar with a light tinted background matching the transaction type.
- Middle slot: Stacked title (`label-lg`) and timestamp/method (`body-sm`).
- Right slot: Right-aligned currency value (`title-md`) stacked over payment status badge.

### Checkboxes & Radio Buttons
- Checkboxes use `6px` radius; radio buttons are circular.
- Unchecked: `1.5px` border `#CBD5E1` (Light) or `#334155` (Dark).
- Checked: `#2A5BFF` fill with a crisp white interior icon. Scale animation of `1.1` on click transition.