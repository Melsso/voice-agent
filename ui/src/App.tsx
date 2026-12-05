import { useState } from 'react'

import ChatBox from "./components/assistant/ChatBox";
import ChatInput from "./components/assistant/ChatControls";

function App() {
  const [messages, setMessages] = useState<string[]>([]);

  function handleSend(message: string) {
    setMessages((prev) => [...prev, message])
  }

  function handlePause() {
    console.log("Pause requested.");
  }

  return (
    <div className="flex flex-row w-full h-screen text-white p-15 gap-15">

      <div className="w-[70%] h-full min-w-0 min-h-0 overflow-hidden bg-gray-900 rounded-xl">
        <iframe src="/api/browser/" title="Browser" className="block w-full h-full border-0"/>
      </div>

      <div className="w-[30%] h-full flex flex-col bg-gray-900 rounded-xl">
        <div className="h-16 shrink-0 flex items-center px-4 border-b border-gray-800">
          <h2 className="font-semibold text-sm">
            Assistant
          </h2>
        </div>

        <ChatBox messages={messages} />

        <ChatInput
          onSend={handleSend}
          onPause={handlePause}
        />
      </div>
    </div>
  );
}

export default App;
