import React, { useCallback, useMemo, useState } from 'react'
import { NotificationContext, type Notification, type NotificationType } from './NotificationContext'

export function NotificationProvider({ children }: { children: React.ReactNode }) {
  const [notifications, setNotifications] = useState<Notification[]>([])

  const dismiss = useCallback((id: number) => {
    setNotifications((prev) => prev.filter((n) => n.id !== id))
  }, [])

  const notify = useCallback((message: string, type: NotificationType = 'success') => {
    const id = Date.now() + Math.random()
    setNotifications((prev) => [...prev.slice(-2), { id, message, type }])
    window.setTimeout(() => dismiss(id), 4000)
  }, [dismiss])

  const value = useMemo(() => ({ notifications, notify, dismiss }), [notifications, notify, dismiss])

  return <NotificationContext.Provider value={value}>{children}</NotificationContext.Provider>
}
