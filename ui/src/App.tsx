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
    <div className="flex flex-row w-full h-screen bg-gray-950 text-white">

      <div className="w-[70%] h-full border-r border-gray-700">
        BROWSER
      </div>

      <div className="w-[30%] h-full flex flex-col bg-gray-900">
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
