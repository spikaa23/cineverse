import { useEffect, useState } from "react"
import { API_URL } from "@/shared/api/client.ts"

interface HealthResponse {
     status: string
     service: string
     version: string
     environment: string
}

export function App() {
     const [health, setHealth] = useState<HealthResponse | null>(null)
     const [error, setError] = useState<string | null>(null)

     useEffect(() => {
          const controller = new AbortController()

          async function checkBackend() {
               try {
                    const res = await fetch(`${API_URL}/health`, {
                         signal: controller.signal,
                    })
                    if (!res.ok) {
                         throw new Error(`HTTP ${res.status}`)
                    }
                    const data: HealthResponse = await res.json()
                    setHealth(data)
               } catch (err) {
                    if (err instanceof DOMException && err.name === "AbortError") {
                         return
                    }
                    setError(err instanceof Error ? err.message : "Unknown error")
               }
          }

          void checkBackend()

          return () => controller.abort()
     }, [])

     return (
          <main className="flex min-h-screen flex-col items-center justify-center bg-zinc-950 p-6 text-zinc-100">
               <div className="w-full max-w-md rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-xl">
                    <h1 className="text-2xl font-bold tracking-tight">Cineverse</h1>
                    <p className="mt-1 text-sm text-zinc-400">
                         Frontend ↔ Backend Connectivity Check
                    </p>

                    <div className="mt-6 rounded-xl border border-zinc-800 bg-zinc-950 p-4 text-sm">
                         {error && <p className="text-red-400">Backend unreachable: {error}</p>}
                         {!error && !health && (
                              <p className="text-zinc-400">Checking backend health...</p>
                         )}
                         {health && (
                              <dl className="space-y-1">
                                   <div className="flex justify-between">
                                        <dt className="text-zinc-400">Status:</dt>
                                        <dd className="font-medium text-emerald-400">
                                             {health.status}
                                        </dd>
                                   </div>
                                   <div className="flex justify-between">
                                        <dt className="text-zinc-400">Service:</dt>
                                        <dd>{health.service}</dd>
                                   </div>
                                   <div className="flex justify-between">
                                        <dt className="text-zinc-400">Version:</dt>
                                        <dd>{health.version}</dd>
                                   </div>
                                   <div className="flex justify-between">
                                        <dt className="text-zinc-400">Environment:</dt>
                                        <dd>{health.environment}</dd>
                                   </div>
                              </dl>
                         )}
                    </div>
               </div>
          </main>
     )
}

export default App
