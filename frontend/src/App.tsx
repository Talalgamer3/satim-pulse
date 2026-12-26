import { useCallback, useEffect, useState } from "react";

import { fetchHealth, fetchOverview } from "./api/client";
import type { HealthResponse } from "./api/types";
import { AskSatimDrawer } from "./components/AskSatimDrawer";
import { ExecutiveBriefModal } from "./components/ExecutiveBriefModal";
import { Layout, type NavTab } from "./components/Layout";
import { MerchantsView } from "./components/MerchantsView";
import { OverviewView } from "./components/OverviewView";
import { PlaybooksAuditView } from "./components/PlaybooksAuditView";
import { SimulatorView } from "./components/SimulatorView";
import { TriageView } from "./components/TriageView";
import { ThemeProvider } from "./context/ThemeContext";

const DEFAULT_TEST_WINDOW = "2026-10-25 → 2026-11-13";

function SatimPulseApp() {
  const [activeTab, setActiveTab] = useState<NavTab>("overview");
  const [selectedMerchantId, setSelectedMerchantId] = useState<string | null>(null);
  const [briefOpen, setBriefOpen] = useState(false);
  const [askOpen, setAskOpen] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [p1Count, setP1Count] = useState<number | null>(null);
  const [testWindowLabel, setTestWindowLabel] = useState<string>(DEFAULT_TEST_WINDOW);

  const refreshShellStatus = useCallback(async () => {
    try {
      const [healthRes, overviewRes] = await Promise.all([
        fetchHealth(),
        fetchOverview().catch(() => null),
      ]);
      setHealth(healthRes);
      setHealthError(false);

      if (overviewRes) {
        setP1Count(overviewRes.network_kpis.open_p1_incidents);
        if (overviewRes.test_window.length === 2) {
          setTestWindowLabel(`${overviewRes.test_window[0]} → ${overviewRes.test_window[1]}`);
        }
      }
    } catch {
      setHealth(null);
      setHealthError(true);
    }
  }, []);

  useEffect(() => {
    void refreshShellStatus();
  }, [refreshShellStatus]);

  const handleSelectTab = useCallback((tab: NavTab) => {
    setActiveTab(tab);
    if (tab !== "merchants") {
      setSelectedMerchantId(null);
    }
  }, []);

  const handleInspectMerchant = useCallback((merchantId: string) => {
    setSelectedMerchantId(merchantId);
    setActiveTab("merchants");
  }, []);

  return (
    <>
      <Layout
        activeTab={activeTab}
        onSelectTab={handleSelectTab}
        onOpenBrief={() => setBriefOpen(true)}
        onOpenAsk={() => setAskOpen(true)}
        health={health}
        healthError={healthError}
        p1Count={p1Count}
        testWindowLabel={testWindowLabel}
      >
        {activeTab === "overview" ? (
          <OverviewView onOpenTriage={() => handleSelectTab("triage")} />
        ) : activeTab === "triage" ? (
          <TriageView
            onTriageUpdated={() => void refreshShellStatus()}
            onSelectMerchant={handleInspectMerchant}
          />
        ) : activeTab === "merchants" ? (
          <MerchantsView
            initialMerchantId={selectedMerchantId}
            onClearInitialMerchant={() => setSelectedMerchantId(null)}
          />
        ) : activeTab === "simulator" ? (
          <SimulatorView />
        ) : (
          <PlaybooksAuditView />
        )}
      </Layout>

      <ExecutiveBriefModal isOpen={briefOpen} onClose={() => setBriefOpen(false)} />
      <AskSatimDrawer
        isOpen={askOpen}
        onClose={() => setAskOpen(false)}
        onSelectMerchant={handleInspectMerchant}
      />
    </>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <SatimPulseApp />
    </ThemeProvider>
  );
}
