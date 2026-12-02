import { Navigate, Route, Routes } from 'react-router-dom'
import Layout from './Layout'
import Attachments from './pages/Attachments'
import Components from './pages/Components'
import Accidents from './pages/Accidents'
import AiImport from './pages/AiImport'
import Disposal from './pages/Disposal'
import Energy from './pages/Energy'
import Finance from './pages/Finance'
import Faults from './pages/Faults'
import Reminders from './pages/Reminders'
import Repairs from './pages/Repairs'
import Overview from './pages/Overview'
import VehicleOverview from './pages/VehicleOverview'
import Inspection from './pages/Inspection'
import Insurance from './pages/Insurance'
import Maintenance from './pages/Maintenance'
import Odometer from './pages/Odometer'
import Settings from './pages/Settings'
import VehicleDetail from './pages/VehicleDetail'
import VehicleForm from './pages/VehicleForm'
import Vehicles from './pages/Vehicles'

export default function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Overview />} />
        <Route path="/overview/:id" element={<VehicleOverview />} />
        <Route path="/vehicles" element={<Vehicles />} />
        <Route path="/vehicles/new" element={<VehicleForm mode="new" />} />
        <Route path="/vehicles/:id" element={<VehicleDetail />} />
        <Route path="/vehicles/:id/edit" element={<VehicleForm mode="edit" />} />
        <Route path="/odometer" element={<Odometer />} />
        <Route path="/maintenance" element={<Maintenance />} />
        <Route path="/faults" element={<Faults />} />
        <Route path="/repairs" element={<Repairs />} />
        <Route path="/components" element={<Components />} />
        <Route path="/energy" element={<Energy />} />
        <Route path="/insurance" element={<Insurance />} />
        <Route path="/inspection" element={<Inspection />} />
        <Route path="/accidents" element={<Accidents />} />
        <Route path="/disposal" element={<Disposal />} />
        <Route path="/reminders" element={<Reminders />} />
        <Route path="/ai" element={<AiImport />} />
        <Route path="/finance" element={<Finance />} />
        <Route path="/attachments" element={<Attachments />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Layout>
  )
}
