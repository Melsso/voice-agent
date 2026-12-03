import type { ChatBoxProps } from "../../types/assistant";

export default function ChatBox({ messages }: ChatBoxProps) {
    return (
        <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
            {messages.length === 0 && (
                <div className="mt-10 text-center">
                    <h3 className="">
                        How can I help?
                    </h3>
                    <p className="text-sm text-gray-500 mt-2">
                        Tell me what you'd like to do in your browser.
                    </p>
                </div>
            )}

            {messages.map((msg, index) => (
                <div key={index} className="flex justify-end">
                    <div className="bg-blue-600 rounded-xl px-3 py-2 text-sm max-w-[90%]">
                        {msg}
                    </div>
                </div>
            ))}
        </div>
    );
}
