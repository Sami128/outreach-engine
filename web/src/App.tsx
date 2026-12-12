import { BrowserRouter, Route, Routes } from "react-router-dom";

import { Layout } from "./components/Layout";
import { AppProvider } from "./lib/app";
import { DraftsProvider } from "./lib/drafts";
import { Brief } from "./pages/Brief";
import { Dashboard } from "./pages/Dashboard";
import { Leads } from "./pages/Leads";
import { Settings } from "./pages/Settings";

export function App() {
  return (
    <BrowserRouter>
      <AppProvider>
        <DraftsProvider>
          <Layout>
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/brief" element={<Brief />} />
              <Route path="/leads" element={<Leads />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="*" element={<Dashboard />} />
            </Routes>
          </Layout>
        </DraftsProvider>
      </AppProvider>
    </BrowserRouter>
  );
}
