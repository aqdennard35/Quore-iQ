# Quore iQ — Frontend

React/TypeScript/Tailwind platform UI for Quore iQ.

## File structure

```
src/
├── App.tsx                    # Main router + modals
├── main.tsx                   # React entry point
├── index.css                  # Tailwind + global styles
├── lib/
│   └── api.ts                 # API client + all TypeScript types
├── components/
│   └── Shell.tsx              # Navigation shell (sidebar + topbar + notifications)
└── pages/
    ├── DealPipeline.tsx       # Home screen — deal table with KPI columns
    ├── ProformaDashboard.tsx  # Agent 1 output — KPI cards, charts, audit trail
    ├── CapitalMatch.tsx       # Agent 2 output — ranked match cards + approval queue
    └── PartnerDatabase.tsx    # Capital partner browser with filters
```

## Lovable deployment

1. Create a new Lovable project
2. Upload all files maintaining the directory structure above
3. Set environment variable: `VITE_API_URL=https://your-api-domain.com/api/v1`
4. Deploy

## Local development

```bash
npm install
cp .env.example .env
# Edit .env with your API URL
npm run dev
# Open http://localhost:5173
```

The app ships with mock data so every page renders without a live API.
Mock data matches the Skyland 245 Duet deal structure.

## Design system

- **Theme**: Deep navy / charcoal institutional dark
- **Primary**: `#3B5BDB` (Quore blue)
- **Fonts**: Sora (headings) + DM Sans (body)
- **Data accent**: green `#22C55E` = good, amber `#EAB308` = caution, red `#EF4444` = bad
- **Background stack**: `#0A0C10` → `#0D1117` → `#141926` (surface hierarchy)

## Pages

### Deal Pipeline (`/deals`)
- Summary cards: total portfolio value, equity tracked, active deal count
- Deal table: address, asset class, status badge, TPC, equity, levered IRR, EMx
- Click any row → opens Proforma Dashboard for that deal
- Create Deal button → modal form

### Proforma Dashboard (`/proforma`)
- Agent 1 trigger button (opens form modal with unit mix + financing inputs)
- Job progress bar while Agent 1 runs
- KPI cards: TPC, equity required, A&D loan, levered IRR, EMx
- Sources & uses stack bar chart
- Partnership waterfall (LP / Sponsor side-by-side)
- Monthly cash flow SVG chart
- Confidence indicator + audit trail

### Capital Match (`/capital`)
- Match results for selected deal
- Stats bar: pending / sent / replied / interested / declined
- Ranked partner cards with match score ring and rationale
- Approve & Send / Reject actions inline
- Email draft panel (click card → slide in)
- Reply sentiment badges when replies arrive

### Approval Queue (`/queue`)
- Global view of all outreach across all deals
- Tabs: Pending / Sent / Replied
- Same approve/reject flow as Capital Match

### Partner Database (`/partners`)
- Search + type filter + debt/equity toggle
- Partner table: name, type, products, geographies, rate range, max LTC
- Click row → detail panel slides in with full profile
