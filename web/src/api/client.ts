/**
 * The one interface every page talks to. Two implementations: `http.ts` (the FastAPI app,
 * SPEC §8) and `mock/` (in-browser demo data). `index.ts` picks one with a single switch.
 *
 * Guest calls take the hotel slug from the URL; manager calls also send the JWT, which is the
 * only source of the manager's hotel on the server (SEC-01).
 */
import type {
  Alert,
  AlertStatus,
  AuthSession,
  Booking,
  BookingFilter,
  ChatRequest,
  ChatResponse,
  ConversationDetail,
  ConversationSummary,
  CoverageAnswer,
  CoverageItem,
  DashboardData,
  Extra,
  ExtraInput,
  HotelDocument,
  HotelListItem,
  HotelPublic,
  HotelSettings,
  HousekeepingToday,
  IsoDate,
  LiveEvent,
  LoginRequest,
  ManagerChatResponse,
  ManagerChatTurn,
  Room,
  RoomGrid,
  RoomInput,
  RoomType,
  RoomTypeInput,
  SettingsUpdate,
  SignupRequest,
  UploadResult,
} from './types'

export class ApiError extends Error {
  readonly status: number
  readonly code: string | undefined

  constructor(status: number, message: string, code?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

/** The request got no complete answer (no network, or the connection was cut off half way). */
export class ConnectionError extends Error {
  constructor(cause?: unknown) {
    super("Couldn't reach HotelFlow. Check your internet connection and try again.", { cause })
    this.name = 'ConnectionError'
  }
}

export interface HotelFlowApi {
  readonly mode: 'mock' | 'http'

  // public
  listHotels(): Promise<HotelListItem[]>
  getHotelPublic(slug: string): Promise<HotelPublic>
  sendChat(slug: string, req: ChatRequest): Promise<ChatResponse>
  endChat(slug: string, conversationId: string): Promise<void>
  signup(req: SignupRequest): Promise<AuthSession>
  login(req: LoginRequest): Promise<AuthSession>

  // manager (JWT)
  getDashboard(slug: string, token: string): Promise<DashboardData>
  getSettings(slug: string, token: string): Promise<HotelSettings>
  updateSettings(slug: string, token: string, body: SettingsUpdate): Promise<HotelSettings>

  listRoomTypes(slug: string, token: string): Promise<RoomType[]>
  createRoomType(slug: string, token: string, body: RoomTypeInput): Promise<RoomType>
  updateRoomType(slug: string, token: string, id: string, body: RoomTypeInput): Promise<RoomType>
  uploadRoomTypeImage(slug: string, token: string, id: string, file: File): Promise<RoomType>

  listRooms(slug: string, token: string): Promise<Room[]>
  createRoom(slug: string, token: string, body: RoomInput): Promise<Room>
  updateRoom(slug: string, token: string, id: string, body: RoomInput): Promise<Room>

  listExtras(slug: string, token: string): Promise<Extra[]>
  createExtra(slug: string, token: string, body: ExtraInput): Promise<Extra>
  updateExtra(slug: string, token: string, id: string, body: ExtraInput): Promise<Extra>

  getRoomGrid(slug: string, token: string, date: IsoDate): Promise<RoomGrid>

  listBookings(slug: string, token: string, filter: BookingFilter): Promise<Booking[]>
  bookingAction(
    slug: string,
    token: string,
    id: string,
    action: 'check-in' | 'check-out' | 'cancel',
  ): Promise<Booking>

  listConversations(slug: string, token: string): Promise<ConversationSummary[]>
  getConversation(slug: string, token: string, id: string): Promise<ConversationDetail>

  listAlerts(slug: string, token: string): Promise<Alert[]>
  updateAlert(slug: string, token: string, id: string, status: AlertStatus): Promise<Alert>

  listDocuments(slug: string, token: string): Promise<HotelDocument[]>
  /** 202: the row is saved and processing runs in the background; poll `listDocuments`. */
  uploadDocument(slug: string, token: string, file: File): Promise<UploadResult>
  /** A live document stops being used for answers (status becomes `superseded`). */
  archiveDocument(slug: string, token: string, id: string): Promise<HotelDocument>
  getCoverage(slug: string, token: string): Promise<CoverageItem[]>
  saveCoverageAnswers(slug: string, token: string, answers: CoverageAnswer[]): Promise<CoverageItem[]>

  managerChat(
    slug: string,
    token: string,
    message: string,
    history?: ManagerChatTurn[],
  ): Promise<ManagerChatResponse>

  // housekeeping or manager (JWT)
  getHousekeepingToday(slug: string, token: string): Promise<HousekeepingToday>

  /**
   * WS /api/{hotel}/live. Returns an unsubscribe function. `onExpired` runs when the server
   * closes the socket because the login expired or was refused (code 1008); no reconnect then.
   * `onResync` runs after a reconnect (a dropped connection, or a tab back after 15 hidden
   * minutes, `api/live.ts`): events in between were missed, so reload what is shown.
   */
  subscribeLive(
    slug: string,
    token: string,
    onEvent: (e: LiveEvent) => void,
    onExpired?: () => void,
    onResync?: () => void,
  ): () => void
}
