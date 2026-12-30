import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import type { Chat } from "@/lib/chat"
import type { Model } from "@/lib/types"

/** How hard a coding agent thinks. */
export function EffortPicker(props: {
  chat: Chat
  efforts: Model[]
  usual?: string | null
  disabled?: boolean
}) {
  const { chat, efforts } = props
  if (efforts.length < 2) return null
  const known = (id?: string | null) => efforts.some((e) => e.id === id)
  const value = known(chat.effort)
    ? chat.effort!
    : known(props.usual)
      ? props.usual!
      : efforts[0].id
  return (
    <NativeSelect
      aria-label="Effort"
      title="Effort: how hard it thinks"
      size="sm"
      className="w-auto shrink-0"
      value={value}
      disabled={props.disabled}
      onChange={(e) =>
        chat.chooseEffort(
          e.target.value === props.usual ? null : e.target.value
        )
      }
    >
      {efforts.map((e) => (
        <NativeSelectOption key={e.id} value={e.id}>
          {e.name}
        </NativeSelectOption>
      ))}
    </NativeSelect>
  )
}
