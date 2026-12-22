import { serve } from "./dock.mjs"

serve(async (message, run) => {
  return `You said: ${message}`
})
