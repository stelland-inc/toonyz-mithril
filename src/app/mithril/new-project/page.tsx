import { MithrilAuthGate } from '@/components/Mithril/auth';
import CreateProjectPage from '@/components/Mithril/CreateProjectPage';

export default function NewProjectPage() {
  return (
    <MithrilAuthGate>
      <CreateProjectPage />
    </MithrilAuthGate>
  );
}