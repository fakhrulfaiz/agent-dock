import { Field } from "@/components/form"
import { Input } from "@/components/ui/input"
import { dock } from "@/lib/dock"
import { idFrom, inFolder } from "@/lib/new-agent"
import { useWatched } from "@/lib/watched"

type Names = { name: string; id: string; idTyped: boolean }

/** Name and folder side by side; the folder follows the name until it is typed. */
export function Naming<T extends Names>(props: {
  value: T
  onChange: (value: T) => void
}) {
  const { value, onChange } = props
  const { agentsDir } = useWatched(dock)
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label="Name">
        {(id) => (
          <Input
            id={id}
            required
            maxLength={200}
            value={value.name}
            onChange={(e) => {
              const name = e.target.value
              onChange({
                ...value,
                name,
                id: value.idTyped ? value.id : idFrom(name),
              })
            }}
          />
        )}
      </Field>
      <Field
        label="Name of its folder"
        note={`Saved in ${inFolder(agentsDir, value.id || "…")}`}
      >
        {(id) => (
          <Input
            id={id}
            required
            maxLength={63}
            pattern="[a-z0-9][a-z0-9\-]{0,62}"
            title="Lower case letters, digits and -"
            className="font-mono text-xs"
            value={value.id}
            onChange={(e) =>
              onChange({
                ...value,
                id: e.target.value,
                idTyped: e.target.value !== "",
              })
            }
          />
        )}
      </Field>
    </div>
  )
}
