import { ChatArea } from '../components/Chat/ChatArea';
import { SystemPanel } from '../components/Chat/SystemPanel';
import { useAppStore } from '../lib/store';

export function ChatPage() {
  const systemPanelOpen = useAppStore((s) => s.systemPanelOpen);
  // NOVA: nothing said yet in this conversation means the window is at rest.
  const atRest = useAppStore((s) => s.messages.length === 0);

  return (
    <div className="flex h-full overflow-hidden">
      <div className="flex-1 min-w-0">
        <ChatArea />
      </div>
      {/* NOVA: at rest the panel's four zeroed metrics compete with the only thing on
          screen. It opens with the first conversation, and the toggle still forces it. */}
      {systemPanelOpen && !atRest && <SystemPanel />}
    </div>
  );
}
