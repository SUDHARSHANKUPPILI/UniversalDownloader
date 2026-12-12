import { createContext } from 'react'

export type NotificationType = 'success' | 'error'

export interface Notification {
  id: number
  message: string
  type: NotificationType
}

export interface NotificationContextValue {
  notifications: Notification[]
  notify: (message: string, type?: NotificationType) => void
  dismiss: (id: number) => void
}

export const NotificationContext = createContext<NotificationContextValue | null>(null)
