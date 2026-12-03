import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import AboutUsModal from './components/AboutUsModal';
import Navbar, { SidebarRail } from './components/Navbar';
import { TerminalProvider, useTerminal } from './context/TerminalContext';
import AuthPage from './pages/AuthPage';
import CalculatorsPage from './pages/CalculatorsPage';
import DataQualityPage from './pages/DataQualityPage';
import HistoryVolatilityPage from './pages/HistoryVolatilityPage';
import MarketMapPage from './pages/MarketMapPage';
import MarketOverviewPage from './pages/MarketOverviewPage';
import ProfilePage from './pages/ProfilePage';
import StocksPage from './pages/StocksPage';
import StrategyBuilderPage from './pages/StrategyBuilderPage';
import WorkspacePage from './pages/WorkspacePage';
import ChartTicksTab from './pages/options/ChartTicksTab';
import OptionChainTab from './pages/options/OptionChainTab';
import OptionsHubPage from './pages/options/OptionsHubPage';
import WatchlistTab from './pages/options/WatchlistTab';

function AppShell() {
  const { aboutOpen, setAboutOpen } = useTerminal();

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-[#07090D] text-slate-900 dark:text-[#F1F5F9] flex flex-col">
      <Navbar />
      <div className="flex-1 flex flex-col lg:flex-row min-w-0">
        <SidebarRail />
        <main className="flex-1 min-w-0">
          <Routes>
            <Route path="/" element={<Navigate to="/workspace" replace />} />
            <Route path="/workspace" element={<WorkspacePage />} />
            <Route path="/overview" element={<MarketOverviewPage />} />

            <Route path="/options" element={<OptionsHubPage />}>
              <Route index element={<Navigate to="/options/watchlist" replace />} />
              <Route path="watchlist" element={<WatchlistTab />} />
              <Route path="chain" element={<OptionChainTab />} />
              <Route path="chart" element={<ChartTicksTab />} />
              <Route path="chart/:insCode" element={<ChartTicksTab />} />
            </Route>

            <Route path="/calculators" element={<CalculatorsPage />} />
            <Route path="/strategies" element={<StrategyBuilderPage />} />
            <Route path="/history" element={<HistoryVolatilityPage />} />
            <Route path="/history/:insCode" element={<HistoryVolatilityPage />} />

            <Route path="/stocks" element={<StocksPage />} />
            <Route path="/market-map" element={<MarketMapPage />} />
            <Route path="/data-quality" element={<DataQualityPage />} />
            <Route path="/auth" element={<AuthPage />} />
            <Route path="/profile" element={<ProfilePage />} />
            <Route path="*" element={<Navigate to="/workspace" replace />} />
          </Routes>
        </main>
      </div>
      <AboutUsModal isOpen={aboutOpen} onClose={() => setAboutOpen(false)} />
    </div>
  );
}

export default function App() {
  return (
    <TerminalProvider>
      <BrowserRouter>
        <AppShell />
      </BrowserRouter>
    </TerminalProvider>
  );
}
