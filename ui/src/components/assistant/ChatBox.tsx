import { useEffect, useRef } from "react";

import { SHOW_TOOL_CALLS } from "../../config";
import type { ChatBoxProps } from "../../types/assistant";

function clip(text: string, max: number): string {
    return text.length > max ? `${text.slice(0, max)}…` : text;
}

export default function ChatBox({ messages }: ChatBoxProps) {
    const endRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        endRef.current?.scrollIntoView({ behavior: "smooth" });
    }, [messages]);

    return (
        <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-3">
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

            {messages.map((msg) => {
                switch (msg.kind) {
                    case "user":
                        return (
                            <div key={msg.id} className="flex justify-end">
                                <div className="bg-blue-600 rounded-xl px-3 py-2 text-sm max-w-[90%] whitespace-pre-wrap">
                                    {msg.text}
                                </div>
                            </div>
                        );
                    case "assistant":
                        return (
                            <div key={msg.id} className="flex justify-start">
                                <div className="bg-gray-800 rounded-xl px-3 py-2 text-sm max-w-[90%] whitespace-pre-wrap">
                                    {msg.text}
                                </div>
                            </div>
                        );
                    case "narration":
                        return (
                            <div key={msg.id} className="text-sm italic text-gray-400 px-1">
                                {msg.text}
                            </div>
                        );
                    case "tool":
                        if (!SHOW_TOOL_CALLS) return null;
                        return (
                            <div key={msg.id} className="rounded-lg border border-gray-800 px-3 py-2 text-xs font-mono text-gray-400">
                                <div>🔧 {msg.name}({clip(msg.args, 120)})</div>
                                {msg.result !== undefined && (
                                    <div className={`mt-1 ${msg.isError ? "text-red-400" : "text-gray-500"}`}>
                                        {clip(msg.result, 200)}
                                    </div>
                                )}
                            </div>
                        );
                    case "system":
                        return (
                            <div key={msg.id} className="text-center text-xs text-gray-500">
                                {msg.text}
                            </div>
                        );
                }
            })}

            <div ref={endRef} />
        </div>
    );
}
