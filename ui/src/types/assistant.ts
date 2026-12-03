export type ChatBoxProps = {
  messages: string[]
}

export type ChatInputProps = {
  onSend: (message: string) => void
  onPause?: () => void
}
