/*
 * Ikony aplikacji. Jeden zestaw: Lucide (licencja ISC), kreska 2 w polu 24, zaokrąglone końce,
 * czyli ten sam rysunek co w ChatGPT. Nazwy zostają po starym zestawie (Phosphor), żeby kod widoków
 * się nie zmieniał; `weight="bold"` daje grubszą kreskę, `weight="fill"` lekkie wypełnienie.
 */
import type { ComponentType, CSSProperties } from 'react';
import * as L from 'lucide-react';

export type IkonaProps = {
  size?: number;
  weight?: 'regular' | 'bold' | 'fill' | 'light';
  className?: string;
  style?: CSSProperties;
  'aria-label'?: string;
  'aria-hidden'?: boolean | 'true' | 'false';
};

function ik(I: ComponentType<L.LucideProps>) {
  function Ikona({ size = 20, weight, ...rest }: IkonaProps) {
    const kreska = weight === 'bold' ? 2.5 : weight === 'light' ? 1.5 : 2;
    const extra = weight === 'fill' ? { fill: 'currentColor', fillOpacity: 0.14 } : {};
    return <I size={size} strokeWidth={kreska} aria-hidden={rest['aria-label'] ? undefined : true} {...extra} {...rest} />;
  }
  return Ikona;
}

/* Nazwy po starym zestawie. */
export const ArrowsClockwise = ik(L.Repeat);
export const ArrowsLeftRight = ik(L.ArrowLeftRight);
export const ArrowUp = ik(L.ArrowUp);
export const Dalej = ik(L.ArrowRight);
export const Odswiez = ik(L.RefreshCw);
export const Ostrzezenie = ik(L.TriangleAlert);
export const Brain = ik(L.Brain);
export const CaretRight = ik(L.ChevronRight);
export const CaretUp = ik(L.ChevronUp);
export const CaretDown = ik(L.ChevronDown);
export const ChartBar = ik(L.ChartColumn);
export const ChatsCircle = ik(L.MessagesSquare);
export const Check = ik(L.Check);
export const CircleNotch = ik(L.LoaderCircle);
export const Clock = ik(L.Clock);
export const Desktop = ik(L.Monitor);
export const KawalekEkranu = ik(L.SquareDashedMousePointer);
export const DownloadSimple = ik(L.Download);
export const EnvelopeSimple = ik(L.Mail);
export const File = ik(L.File);
export const FilePdf = ik(L.FileText);
export const FileText = ik(L.FileText);
export const FileXls = ik(L.FileSpreadsheet);
export const Gauge = ik(L.Gauge);
export const GearSix = ik(L.Settings);
export const HardDrives = ik(L.Server);
export const List = ik(L.Menu);
export const Lock = ik(L.Lock);
export const MagnifyingGlass = ik(L.Search);
export const NotePencil = ik(L.SquarePen);
export const Paperclip = ik(L.Paperclip);
export const PencilSimple = ik(L.Pencil);
export const PlugsConnected = ik(L.Plug);
export const Plus = ik(L.Plus);
export const Receipt = ik(L.Receipt);
export const SidebarSimple = ik(L.PanelLeft);
export const SunHorizon = ik(L.Sunrise);
export const Trash = ik(L.Trash2);
export const UserPlus = ik(L.UserPlus);
export const UsersThree = ik(L.Users);
export const X = ik(L.X);

/* Nowe. */
export const Pin = ik(L.Pin);
export const PinOff = ik(L.PinOff);
export const Folder = ik(L.Folder);
export const FolderOpen = ik(L.FolderOpen);
export const FolderPlus = ik(L.FolderPlus);
export const Kropki = ik(L.Ellipsis);
export const Slonce = ik(L.Sun);
export const Ksiezyc = ik(L.Moon);
export const Obraz = ik(L.Image);
export const Globus = ik(L.Globe);
export const Teleskop = ik(L.Telescope);
export const Iskry = ik(L.Sparkles);
export const Wyloguj = ik(L.LogOut);
export const Pomoc = ik(L.CircleHelp);
export const Dzwonek = ik(L.Bell);
export const DzwonekCisza = ik(L.BellOff);
export const Nieprzeczytane = ik(L.MailOpen);
export const Glosnik = ik(L.Volume2);
export const Rozgalezienie = ik(L.GitBranch);
export const Odpowiedz = ik(L.Reply);
export const Zapamietaj = ik(L.BookmarkPlus);
export const Wyslij = ik(L.Send);
export const Zaznaczenie = ik(L.TextCursor);
export const Tarcza = ik(L.ShieldCheck);
export const Baza = ik(L.Database);
export const Klucz = ik(L.KeyRound);
export const Osoba = ik(L.User);
export const Archiwum = ik(L.Archive);
export const Dom = ik(L.House);
export const Kalendarz = ik(L.CalendarClock);
export const Biblioteka = ik(L.Library);
export const Siatka = ik(L.LayoutGrid);
export const W_dol = ik(L.ChevronDown);
export const Wstecz = ik(L.ArrowLeft);
export const Zewnetrzny = ik(L.ExternalLink);
export const Rozciagnij = ik(L.Maximize2);
export const Zwin = ik(L.Minimize2);
export const Paleta = ik(L.Palette);
export const Piorun = ik(L.Zap);
export const Klawiatura = ik(L.Keyboard);
export const Suwaki = ik(L.SlidersHorizontal);
export const Klocki = ik(L.Blocks);
export const Laptop = ik(L.Laptop);
export const Telefon = ik(L.Smartphone);
export const Ksiazka = ik(L.BookOpen);
export const Hasz = ik(L.Hash);
export const Malpa = ik(L.AtSign);
export const Wiadomosc = ik(L.MessageCircle);
export const Graj = ik(L.Play);
export const Pauza = ik(L.CirclePause);
export const Jezyk = ik(L.Languages);
export const Historia = ik(L.History);
export const Odlacz = ik(L.Unplug);
export const Kopiuj = ik(L.Copy);
export const Uzytkownik = ik(L.CircleUser);
export const Udostepnij = ik(L.Share2);
export const Rozdzka = ik(L.WandSparkles);

/* Hasła i „Co nowego”. */
export const Oko = ik(L.Eye);
export const OkoZamkniete = ik(L.EyeOff);
export const Wzrost = ik(L.TrendingUp);
export const Naprawa = ik(L.Wrench);
export const Okno = ik(L.AppWindow);
/* Sekcja Wiedza (app/Wiedza.tsx): ustalenia. */
export const Uscisk = ik(L.Handshake);
export const Tabela = ik(L.Table2);
export const ListaKrokow = ik(L.ListChecks);
/** „Zatrzymaj” pracę Kamila w polu wpisu (kwadrat jak w odtwarzaczu i w ChatGPT). */
export const Stop = ik(L.Square);
export const Mikrofon = ik(L.Mic);
/** Sterowanie Makiem w zgodach systemu. */
export const Kursor = ik(L.MousePointer2);
/** „Przywróć zalecane” w menu modelu. */
export const Przywroc = ik(L.RotateCcw);
