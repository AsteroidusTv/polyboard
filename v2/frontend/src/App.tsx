import { useEffect, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { api, type Capabilities } from "./lib/api";
import { CommandPalette } from "./components/CommandPalette";
import { TopBar } from "./components/TopBar";
import { JournalPage } from "./pages/JournalPage";
import { MarketDossierPage } from "./pages/MarketDossierPage";
import { PortfolioPage } from "./pages/PortfolioPage";
import { ScreenerPage } from "./pages/ScreenerPage";

function TerminalShell() {
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [wallet, setWallet] = useState(() => {
    const fromUrl = new URLSearchParams(window.location.search).get("wallet");
    if (fromUrl) return fromUrl;
    try {
      return localStorage.getItem("polyboard_v2_wallet") || "";
    } catch {
      return "";
    }
  });

  useEffect(() => {
    api.capabilities().then(setCapabilities).catch(() => setCapabilities(null));
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const handleWalletChange = (next: string) => {
    setWallet(next);
    try {
      if (next) localStorage.setItem("polyboard_v2_wallet", next);
      else localStorage.removeItem("polyboard_v2_wallet");
    } catch {
      /* ignore */
    }
  };

  return (
    <div className="app-shell">
      <TopBar
        capabilities={capabilities}
        wallet={wallet}
        onWalletChange={handleWalletChange}
        onOpenPalette={() => setPaletteOpen(true)}
      />
      <main className="page-body">
        <Routes>
          <Route path="/" element={<ScreenerPage />} />
          <Route path="/m/:slug" element={<MarketDossierPage capabilities={capabilities} />} />
          <Route path="/portfolio" element={<PortfolioPage wallet={wallet} />} />
          <Route path="/journal" element={<JournalPage />} />
        </Routes>
      </main>
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
    </div>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <TerminalShell />
    </BrowserRouter>
  );
}
