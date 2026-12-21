import { MithrilAuthGate } from '@/components/Mithril/auth';
import DirectionTest from '@/components/Mithril/DirectionTest';

const DirectionTestPage = () => {
  return (
    <MithrilAuthGate>
      <DirectionTest />
    </MithrilAuthGate>
  );
};

export default DirectionTestPage;
