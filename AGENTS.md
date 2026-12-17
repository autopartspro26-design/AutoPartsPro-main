Proceed with Phase 5: Products Catalogue Redesign.

The Dashboard, Billing / POS and Barcode Stock Manager redesigns are approved. Follow their existing visual design system.

## 1. First inspect the existing implementation

Before editing:
- Inspect `renderProducts()` and identify how it is shared with Inventory and Vehicle Compatibility.
- Inspect product search, filters, sorting, registration, editing, deletion/deactivation and role permissions.
- Identify unnecessary information, duplicate controls and excessive spacing.
- Do not start editing until you understand which components are shared.

## 2. Products page redesign

Create a clean, professional product catalogue focused on quickly finding and managing spare parts.

Improve:
- Page heading and summary information.
- Product search by name, SKU, barcode, brand and part number.
- Useful category and stock-status filters.
- Clear product table with readable spacing.
- Product identification and essential inventory information.

Prioritize these columns:
1. Product / Part Name
2. SKU / Part Number
3. Brand / Category
4. Selling Price
5. Current Stock
6. Minimum Stock / Status
7. Actions

Show barcode and rack information where useful, without overcrowding the main table. Use a product detail or edit view for secondary information if the existing implementation supports it.

Keep product registration and editing easy to access.

## 3. Remove unnecessary UI

- Remove redundant descriptions and decorative elements.
- Avoid repeating information already visible in the table.
- Remove duplicate actions or controls only when they provide no additional value.
- Keep useful search, filters, stock indicators and product actions.
- Do not add unnecessary charts, widgets or new features.

## 4. Shared renderer protection

Products, Inventory and Vehicle Compatibility currently share `renderProducts()`.

Important:
- Make the redesigned catalogue specific to the Products page.
- Use conditional rendering or a small reusable component where necessary.
- Do not unintentionally redesign Inventory or Vehicle Compatibility.
- Preserve their existing functionality and layouts until their respective phases.

## 5. Strict functionality preservation

Do NOT change:
- Product data structures or TypeScript interfaces.
- Product registration or editing business logic.
- Product IDs, SKUs or barcodes.
- Stock calculations or inventory movements.
- Product search and lookup behavior.
- POS barcode lookup.
- Product activation/deactivation logic.
- Role permissions.
- localStorage structure or existing records.
- Barcode Test Lab or Barcode Stock Manager.
- Dashboard or POS designs.

No backend, database, authentication, payment integration or new dependencies.

Prefer modifying only `src/App.tsx`. If another file needs modification, explain why before editing.

## 6. Testing requirements

Verify:
- Product catalogue loads all existing products.
- Search works for name, SKU, barcode, brand and part number.
- Category and stock-status filters work.
- Product registration works.
- Product editing works.
- Product actions respect Admin, Billing Staff and Viewer permissions.
- Product data survives refresh.
- POS can still find products by barcode and SKU.
- Inventory page remains unchanged.
- Vehicle Compatibility page remains unchanged.
- Dashboard and POS regression suites pass.
- Desktop 1440×900, tablet 768×1024 and mobile 390×844 layouts have no horizontal overflow.

Run:
- `npx tsc --noEmit`
- `pnpm run build`
- Relevant Playwright tests.

Report exact modified files, test exit codes, failures and screenshots.

Stop after Phase 5. Do not start Inventory redesign until I review and approve this phase.# figma-make-app

React + Vite + Tailwind CSS project running inside Figma Make.

## Development Server

A Vite development server is **already running** on `$PORT` (default 8443). You don't need to start it manually.

- Preview URL: The user can access the running app through the preview panel
- Hot reload: Changes to source files are reflected immediately

## Project Structure

This is the canonical project structure. Start with task-relevant files below. Only follow imports or inspect other files when required, when a documented path is missing, or when the repository contradicts this guide.

- `src/main.tsx` - React entrypoint; imports `src/index.css` and mounts `src/App.tsx` into the `#root` element
- `src/App.tsx` - Primary application component and the usual starting point for UI work
- `src/index.css` - Global CSS entrypoint and Tailwind CSS v4 import
- `index.html` - Vite HTML shell containing the `#root` element and loading `src/main.tsx`
- `package.json` - Project dependencies and the Vite build, development, preview, and formatting scripts
- `vite.config.ts` - Vite configuration with React, Tailwind CSS v4, and Figma Make plugins plus the `@` alias for `src`
- `.mise.toml` - Toolchain versions for Node.js and pnpm

## Dependencies

- Runtime: React 19 and React DOM 19
- Styling: Tailwind CSS v4 with the `@tailwindcss/vite` plugin
- Build tooling: Vite 8, TypeScript 5.7, and `@vitejs/plugin-react`
- Formatting: oxfmt

## Styling

This project uses **Tailwind CSS v4** through the `@tailwindcss/vite` plugin configured in `vite.config.ts`. `src/index.css` imports Tailwind with `@import 'tailwindcss';`. Use Tailwind utility classes directly in JSX and put global CSS or Tailwind v4 theme customization in `src/index.css`. This scaffold does not need a Tailwind config file or PostCSS config.

`src/main.tsx` imports `src/index.css`, so global font wiring belongs in `src/index.css`. Keep CSS `@import` statements first, then add any `@font-face` rules and font-family defaults there.

Tailwind emits utility classes in `@layer utilities`, and CSS outside any cascade layer overrides every layer regardless of specificity. Put global element styles, such as resets and defaults for `body`, headings, `button`, or `input`, inside `@layer base { ... }` so utility classes on those elements still apply. Tailwind's Preflight already applies `box-sizing: border-box`, removes default margins, and sets `font: inherit` on form controls, so do not repeat those rules.
