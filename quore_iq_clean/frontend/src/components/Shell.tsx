// src/components/Shell.tsx
// Navigation shell — sidebar + topbar + notification bell
// Dark institutional theme: deep navy / charcoal / steel

import { useState, useEffect } from "react";
import { notifications, type Notification } from "../lib/api";

interface ShellProps {
  children: React.ReactNode;
  activePage: "deals" | "proforma" | "capital" | "partners" | "queue";
  onNavigate: (page: string, params?: Record<string, string>) => void;
  dealName?: string;
}

const NAV_ITEMS = [
  {
    id: "deals",
    label: "Deal Pipeline",
    icon: (
      <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
        <path d="M2 4.5A2.5 2.5 0 014.5 2h11A2.5 2.5 0 0118 4.5v11a2.5 2.5 0 01-2.5 2.5h-11A2.5 2.5 0 012 15.5v-11zM4.5 4a.5.5 0 00-.5.5v11a.5.5 0 00.5.5h11a.5.5 0 00.5-.5v-11a.5.5 0 00-.5-.5h-11zM7 7.5a.5.5 0 01.5-.5h5a.5.5 0 010 1h-5a.5.5 0 01-.5-.5zm0 3a.5.5 0 01.5-.5h5a.5.5 0 010 1h-5a.5.5 0 01-.5-.5zm0 3a.5.5 0 01.5-.5h3a.5.5 0 010 1h-3a.5.5 0 01-.5-.5z" />
      </svg>
    ),
  },
  {
    id: "proforma",
    label: "Proforma",
    icon: (
      <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
        <path d="M10.75 2.75a.75.75 0 00-1.5 0v8.614L6.295 8.235a.75.75 0 10-1.09 1.03l4.25 4.5a.75.75 0 001.09 0l4.25-4.5a.75.75 0 00-1.09-1.03l-2.955 3.129V2.75z" />
        <path d="M3.5 12.75a.75.75 0 00-1.5 0v2.5A2.75 2.75 0 004.75 18h10.5A2.75 2.75 0 0018 15.25v-2.5a.75.75 0 00-1.5 0v2.5c0 .69-.56 1.25-1.25 1.25H4.75c-.69 0-1.25-.56-1.25-1.25v-2.5z" />
      </svg>
    ),
  },
  {
    id: "capital",
    label: "Capital Match",
    icon: (
      <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
        <path d="M10 1a.75.75 0 01.75.75v1.5a.75.75 0 01-1.5 0v-1.5A.75.75 0 0110 1zm0 13a.75.75 0 01.75.75v1.5a.75.75 0 01-1.5 0v-1.5A.75.75 0 0110 14zM1 10a.75.75 0 01.75-.75h1.5a.75.75 0 010 1.5h-1.5A.75.75 0 011 10zm13 0a.75.75 0 01.75-.75h1.5a.75.75 0 010 1.5h-1.5A.75.75 0 0114 10z" />
        <path fillRule="evenodd" d="M10 4.5a5.5 5.5 0 100 11 5.5 5.5 0 000-11zM3 10a7 7 0 1114 0 7 7 0 01-14 0z" clipRule="evenodd" />
      </svg>
    ),
  },
  {
    id: "queue",
    label: "Approval Queue",
    icon: (
      <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
        <path fillRule="evenodd" d="M16.704 4.153a.75.75 0 01.143 1.052l-8 10.5a.75.75 0 01-1.127.075l-4.5-4.5a.75.75 0 011.06-1.06l3.894 3.893 7.48-9.817a.75.75 0 011.05-.143z" clipRule="evenodd" />
      </svg>
    ),
  },
  {
    id: "partners",
    label: "Partners DB",
    icon: (
      <svg viewBox="0 0 20 20" fill="currentColor" className="w-4 h-4">
        <path d="M7 8a3 3 0 100-6 3 3 0 000 6zM14.5 9a2.5 2.5 0 100-5 2.5 2.5 0 000 5zM1.615 16.428a1.224 1.224 0 01-.569-1.175 6.002 6.002 0 0111.908 0c.058.467-.172.92-.57 1.174A9.953 9.953 0 017 18a9.953 9.953 0 01-5.385-1.572zM14.5 16h-.106c.07-.297.088-.611.048-.933a7.47 7.47 0 00-1.588-3.755 4.502 4.502 0 015.874 2.636.818.818 0 01-.36.98A7.465 7.465 0 0114.5 16z" />
      </svg>
    ),
  },
];

export default function Shell({ children, activePage, onNavigate, dealName }: ShellProps) {
  const [notifs, setNotifs] = useState<Notification[]>([]);
  const [showNotifs, setShowNotifs] = useState(false);
  const unreadCount = notifs.filter((n) => !n.is_read).length;

  useEffect(() => {
    notifications.list().then(setNotifs).catch(() => {});
    const id = setInterval(() => {
      notifications.list().then(setNotifs).catch(() => {});
    }, 30_000);
    return () => clearInterval(id);
  }, []);

  return (
    <div style={{ fontFamily: "'DM Sans', 'Sora', sans-serif" }}
         className="flex h-screen bg-[#0A0C10] text-[#E2E8F0] overflow-hidden">

      {/* ── Sidebar ─────────────────────────────────────────────── */}
      <aside className="w-56 flex-shrink-0 flex flex-col border-r border-[#1E2433]"
             style={{ background: "linear-gradient(180deg, #0D1117 0%, #0A0C10 100%)" }}>

        {/* Logo */}
        <div className="px-5 py-5 border-b border-[#1E2433]">
          <div className="flex items-center gap-2.5">
            {/* Hexagon mark — recreated from brand */}
            <svg viewBox="0 0 32 32" className="w-7 h-7 flex-shrink-0">
              <polygon points="16,2 28,9 28,23 16,30 4,23 4,9"
                fill="none" stroke="#2A3F7E" strokeWidth="2"/>
              <polygon points="16,6 25,11 25,21 16,26 7,21 7,11"
                fill="none" stroke="#3B5BDB" strokeWidth="1.5" opacity="0.7"/>
              <text x="16" y="21" textAnchor="middle"
                fill="#3B5BDB" fontSize="11" fontWeight="700"
                fontFamily="'DM Sans', sans-serif">Q</text>
            </svg>
            <div>
              <div className="text-[11px] font-bold tracking-[0.15em] text-[#3B5BDB] uppercase">Quore</div>
              <div className="text-[9px] tracking-[0.2em] text-[#4B5563] uppercase mt-0.5">iQ Platform</div>
            </div>
          </div>
        </div>

        {/* Nav */}
        <nav className="flex-1 px-3 py-4 space-y-0.5">
          {NAV_ITEMS.map((item) => {
            const active = activePage === item.id;
            return (
              <button
                key={item.id}
                onClick={() => onNavigate(item.id)}
                className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-left text-[13px] transition-all duration-150 ${
                  active
                    ? "bg-[#1A2340] text-[#93B4FF] font-medium"
                    : "text-[#6B7280] hover:text-[#CBD5E1] hover:bg-[#141926]"
                }`}
              >
                <span className={active ? "text-[#3B5BDB]" : ""}>{item.icon}</span>
                {item.label}
                {item.id === "queue" && unreadCount > 0 && (
                  <span className="ml-auto text-[10px] font-bold bg-[#3B5BDB] text-white px-1.5 py-0.5 rounded-full">
                    {unreadCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {/* Footer */}
        <div className="px-4 py-4 border-t border-[#1E2433]">
          <div className="text-[10px] text-[#374151] tracking-wider uppercase">
            Strategic Stewardship
          </div>
          <div className="text-[10px] text-[#374151]">Professional Execution</div>
        </div>
      </aside>

      {/* ── Main area ────────────────────────────────────────────── */}
      <div className="flex-1 flex flex-col overflow-hidden">

        {/* Topbar */}
        <header className="h-12 flex items-center justify-between px-6 border-b border-[#1E2433] flex-shrink-0"
                style={{ background: "#0D1117" }}>
          <div className="flex items-center gap-2 text-[13px]">
            <span className="text-[#374151]">Quore iQ</span>
            {dealName && (
              <>
                <span className="text-[#1E2433]">›</span>
                <span className="text-[#93B4FF]">{dealName}</span>
              </>
            )}
          </div>
          <div className="flex items-center gap-3">
            {/* Notification bell */}
            <div className="relative">
              <button
                onClick={() => setShowNotifs(!showNotifs)}
                className="relative p-1.5 text-[#4B5563] hover:text-[#93B4FF] transition-colors"
              >
                <svg viewBox="0 0 20 20" fill="currentColor" className="w-4.5 h-4.5 w-[18px] h-[18px]">
                  <path d="M4.214 3.227a.75.75 0 00-1.156-.956 8.97 8.97 0 00-1.856 3.826.75.75 0 001.466.316 7.47 7.47 0 011.546-3.186zM16.942 2.271a.75.75 0 00-1.157.956 7.47 7.47 0 011.547 3.186.75.75 0 001.466-.316 8.97 8.97 0 00-1.856-3.826zM10 2a6 6 0 00-6 6c0 1.887-.454 3.665-1.257 5.234a.75.75 0 00.515 1.076 32.91 32.91 0 003.256.508 3.5 3.5 0 006.972 0 32.903 32.903 0 003.256-.508.75.75 0 00.515-1.076A11.448 11.448 0 0116 8a6 6 0 00-6-6zm0 14.5a2 2 0 01-1.95-1.557 33.54 33.54 0 003.9 0A2 2 0 0110 16.5z" />
                </svg>
                {unreadCount > 0 && (
                  <span className="absolute -top-0.5 -right-0.5 w-3.5 h-3.5 bg-[#3B5BDB] text-white text-[8px] font-bold rounded-full flex items-center justify-center">
                    {unreadCount > 9 ? "9+" : unreadCount}
                  </span>
                )}
              </button>

              {/* Notification dropdown */}
              {showNotifs && (
                <div className="absolute right-0 top-8 w-80 bg-[#0D1117] border border-[#1E2433] rounded-xl shadow-2xl z-50 overflow-hidden">
                  <div className="px-4 py-3 border-b border-[#1E2433] flex items-center justify-between">
                    <span className="text-[12px] font-semibold text-[#CBD5E1]">Notifications</span>
                    <span className="text-[10px] text-[#4B5563]">{unreadCount} unread</span>
                  </div>
                  <div className="max-h-72 overflow-y-auto">
                    {notifs.length === 0 ? (
                      <div className="px-4 py-6 text-center text-[12px] text-[#374151]">
                        No notifications
                      </div>
                    ) : (
                      notifs.slice(0, 8).map((n) => (
                        <button
                          key={n.id}
                          onClick={() => {
                            if (n.action_url) {
                              const parts = n.action_url.split("/");
                              if (parts[1] === "deals") onNavigate("deals");
                            }
                            notifications.markRead(n.id).catch(() => {});
                            setShowNotifs(false);
                          }}
                          className={`w-full px-4 py-3 text-left border-b border-[#141926] hover:bg-[#141926] transition-colors ${
                            !n.is_read ? "bg-[#111827]" : ""
                          }`}
                        >
                          <div className="flex items-start gap-2">
                            {!n.is_read && (
                              <div className="w-1.5 h-1.5 bg-[#3B5BDB] rounded-full mt-1.5 flex-shrink-0" />
                            )}
                            <div className={!n.is_read ? "" : "pl-3.5"}>
                              <div className="text-[12px] font-medium text-[#CBD5E1] leading-snug">
                                {n.title}
                              </div>
                              {n.body && (
                                <div className="text-[11px] text-[#4B5563] mt-0.5 line-clamp-2">
                                  {n.body}
                                </div>
                              )}
                            </div>
                          </div>
                        </button>
                      ))
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* User avatar */}
            <div className="w-7 h-7 rounded-full bg-[#1A2340] border border-[#2A3F7E] flex items-center justify-center text-[11px] font-bold text-[#3B5BDB]">
              AQ
            </div>
          </div>
        </header>

        {/* Page content */}
        <main className="flex-1 overflow-auto"
              style={{ background: "linear-gradient(160deg, #0A0C10 0%, #0D1117 100%)" }}>
          {children}
        </main>
      </div>
    </div>
  );
}
