using System.Diagnostics;
using AiMouse.Capture;
using AiMouse.Configuration;
using AiMouse.Localization;
using AiMouse.Input;
using AiMouse.Interop;
using AiMouse.Start;
using AiMouse.Ui;
using AiMouse.Update;
using AiMouse.Vision;

namespace AiMouse;

/// <summary>
/// Wires everything together: the global gesture hook, the selection overlay, the
/// prompt menu and the vision request. Lives for the whole process lifetime.
/// </summary>
internal sealed class TrayApplicationContext : ApplicationContext
{
    /// <summary>Time given to the compositor to repaint the area the overlay covered.</summary>
    private const int OverlayRepaintDelayMs = 60;

    /// <summary>Ruheplatz des unsichtbaren Besitzerfensters – ausserhalb jedes
    /// Bildschirms. Verlassen wird er nur fuer die Dauer eines Dialogs, siehe
    /// <see cref="AufBildschirmDerMaus{T}"/>.</summary>
    private static readonly Point OwnerVersteck = new(-32000, -32000);

    private readonly Form _owner;
    private readonly NotifyIcon _trayIcon;
    private readonly SelectionOverlay _overlay;
    private readonly MouseGestureHook _hook;
    private readonly ContextMenuStrip _promptMenu;

    private AppSettings _settings;

    /// <summary>Der Jarvis-Client – LANGLEBIG, nicht je Auswertung neu.
    ///
    /// ⚠ Er traegt das Sitzungstoken. Bis 2026-09-09 wurde der Client je
    /// Auswertung erzeugt und wieder verworfen; das war richtig, solange er nur
    /// eine Adresse und einen API-Key hielt. Mit einer Anmeldung waere es der
    /// Zwang, sich bei JEDEM aufgezogenen Rahmen neu anzumelden.
    /// </summary>
    private JarvisClient _client;
    private IReadOnlyList<PromptItem> _prompts;

    /// <summary>Warum die Fragenliste nicht vom Server kam – oder <c>null</c>.
    ///
    /// ⚠ BIS 1.0.9 GAB ES DAS NICHT, und der Fehlschlag war komplett still:
    /// das Menue fiel auf die DREI eingebauten Fragen zurueck, ohne ein Wort.
    /// Gemeldet am 2026-09-15 („weiterhin OHNE das vollstaendige Fragen-Menue")
    /// – und von hier aus nicht diagnostizierbar, weil der Grund weggeworfen
    /// wurde. `promptsError` (Zeile ~80) war dafuer vorgesehen und wurde NIE
    /// gesetzt: toter Code.
    /// </summary>
    private string? _fragenFehler;

    /// <summary>Screenshot waiting for the user to pick a prompt; owned by this class.</summary>
    private Bitmap? _pendingCapture;

    private bool _promptChosen;

    /// <summary>Throttles the replay warning: it repeats per click while it applies.</summary>
    private DateTime _lastReplayWarningUtc = DateTime.MinValue;

    /// <summary>Non-null while the settings dialog is open, to keep it single-instance.</summary>
    private SettingsWindow? _settingsWindow;

    public TrayApplicationContext()
    {
        _settings = ConfigStore.LoadSettings(out string? settingsError);
        // Die Sprache steht in der settings.json (der Server schreibt sie beim
        // Paketbau) und muss VOR dem ersten Fenster gelten – sonst traegt die
        // Anmeldemaske deutsche Beschriftungen in einem englischen Haus.
        Texte.Anwenden(_settings);
        _client = new JarvisClient(_settings);
        // ⚠ KEINE prompts.json MEHR. Bis zur ersten Anmeldung gelten die
        // eingebauten Fragen; danach holt `FragenNachladenAsync` die des
        // Benutzers vom Server. Ohne diesen Zwischenzustand waere das Menue
        // beim allerersten Rahmen leer.
        // ⚠ GEMERKTE SITZUNG UND FRAGEN – ohne Serveraufruf.
        //
        // Nach dem ERSTEN Start ist alles eingerichtet: das Token liegt (per
        // DPAPI an dieses Windows-Konto gebunden) in der Registry, die Fragen
        // daneben. Damit steht das Menue sofort und richtig, auch wenn der
        // Server gerade langsam oder nicht erreichbar ist.
        //
        // Ist das Token abgelaufen, faellt das beim ersten echten Aufruf auf
        // (401 -> AnmeldungNoetigException) und der vorhandene Weg fragt neu.
        // Es hier zu pruefen kostete einen Serveraufruf bei JEDEM Start und
        // beantwortete doch nur dieselbe Frage.
        _client.TokenSetzen(ConfigStore.LoadToken());
        List<PromptItem> gemerkt = ConfigStore.LoadPrompts();
        // Die eingebauten Fragen sind der Zwischenzustand VOR der ersten
        // Anmeldung – ohne sie waere das Menue beim allerersten Rahmen leer.
        _prompts = gemerkt.Count > 0 ? gemerkt : PromptItem.Defaults;
        string? promptsError = null;

        // Off-screen 1×1 window: owns the message pump for the hook callbacks and
        // gives the context menu a foreground window so it dismisses correctly.
        _owner = new Form
        {
            FormBorderStyle = FormBorderStyle.None,
            StartPosition = FormStartPosition.Manual,
            Location = OwnerVersteck,
            Size = new Size(1, 1),
            ShowInTaskbar = false,
            Opacity = 0d,
        };
        _owner.Show();

        _overlay = new SelectionOverlay();

        _promptMenu = new ContextMenuStrip { ShowImageMargin = false };
        _promptMenu.Closed += OnPromptMenuClosed;
        BuildPromptMenu();

        _trayIcon = new NotifyIcon
        {
            Icon = TrayIconFactory.Create(),
            Visible = true,
            Text = $"{Texte.Marke} — {Texte.TrayHinweis}",
            ContextMenuStrip = BuildTrayMenu(),
        };

        // ⚠ UEBER `TastenAus`, NICHT direkt: sonst gaelte die Aufloesung der
        //    zwei Tastenfelder erst nach dem ersten Speichern, und bis dahin
        //    koennten beide gleichzeitig aktiv sein.
        (GestenTaste _g0, GestenTaste _d0) = TastenAus(_settings);
        _hook = new MouseGestureHook(_owner, _settings.DragThreshold)
        {
            GesteVerlangt = _g0,
            Durchreichen = _d0,
        };
        // Nach dem Halten pruefen, ob dort ein ziehbares Objekt liegt. Als
        // Delegat, damit der Hook ohne UI Automation testbar bleibt.
        //
        // ⚠ DIE ZEITGRENZE IST KLEINER ALS DIE VERWEILZEIT: die Abfrage geht
        //    in eine fremde Anwendung, und der Benutzer haelt waehrenddessen
        //    die Taste. Wer hier eine Sekunde wartet, laesst ihn eine Sekunde
        //    lang glauben, die Anwendung haenge.
        _hook.LiegtObjektUnter = p => ZiehbarPruefer.LiegtObjektUnter(
            p, TimeSpan.FromMilliseconds(250));

        // ⚠ EIN LAUFENDER RAHMEN MUSS WEG, sobald der Klick der Anwendung
        //    gehoert – sonst bleibt ein Auswahlrechteck ueber einem
        //    Ziehvorgang stehen, das der Benutzer nicht mehr los wird.
        _hook.Durchgereicht += () =>
        {
            _overlay.EndSelection();
            DiscardPendingCapture();
        };

        _hook.DragStarted += point => _overlay.BeginSelection(point);
        _hook.DragMoved += point => _overlay.UpdateSelection(point);
        _hook.DragCompleted += OnDragCompleted;
        _hook.ReplayFailed += OnReplayFailed;

        try
        {
            _hook.Install();
        }
        catch
        {
            // Nothing is running yet, so tear the half-built context down here rather
            // than leaving a stray tray icon behind; Program reports the failure.
            Dispose(true);
            throw;
        }

        string? startupWarning = settingsError ?? promptsError;
        if (startupWarning is not null)
        {
            _trayIcon.ShowBalloonTip(5000, Texte.Marke, startupWarning, ToolTipIcon.Warning);
        }

        // ⚠ ANMELDUNG UND FRAGEN BEIM START – ausdrueckliche Vorgabe vom
        // 2026-09-09 ("Die Anwendung muss das beim Start laden!").
        //
        // `BeginInvoke` und nicht der direkte Aufruf: der Konstruktor laeuft,
        // BEVOR die Nachrichtenschleife steht. Ein modaler Dialog von hier aus
        // haette kein Fenster, an dem er haengen kann – die Anmeldemaske
        // erschiene hinter allem anderen oder gar nicht. So wird sie im ersten
        // freien Takt geoeffnet, wenn die Anwendung bereits laeuft.
        _owner.BeginInvoke(new Action(() => { _ = StartAnmeldungAsync(); }));

        // ⚠ ANTWORT AUF EINEN ZWEITEN START (Tastenkombination bei bereits
        // laufender Anwendung). Der Rueckruf kommt aus einem POOL-THREAD –
        // `BeginInvokeOnOwner` ist Pflicht, ein Fensterzugriff von dort waere
        // ein Fehler, den nur ein echter Windows-Lauf zeigt.
        //
        // Die Reaktion ist bewusst eine BLASE und kein Auswahlmodus: den
        // anzustossen hiesse, die Zustandslogik im Hook-Callback zu verdoppeln,
        // und der steht unter `LowLevelHooksTimeout`. Die Blase sagt, dass die
        // Taste angekommen ist, und wie es weitergeht – mehr verspricht sie
        // nicht.
        Zweitstart.Beobachten(() => BeginInvokeOnOwner(() =>
            _trayIcon.ShowBalloonTip(4000, Texte.Marke, Texte.LaeuftBereitsBlase,
                                     ToolTipIcon.Info)));
    }

    /// <summary>Kuerzt eine Ausnahme auf einen Satz fuer das Menue.</summary>
    private static string Kurzgrund(Exception ex)
    {
        string t = (ex.Message ?? string.Empty).Trim().ReplaceLineEndings(" ");
        if (t.Length == 0) { t = ex.GetType().Name; }
        return t.Length > 90 ? t.Substring(0, 89) + "…" : t;
    }

    private void BuildPromptMenu()
    {
        _promptMenu.Items.Clear();

        foreach (PromptItem prompt in _prompts)
        {
            var item = new ToolStripMenuItem(prompt.Title) { Tag = prompt };
            item.Click += OnPromptItemClicked;
            _promptMenu.Items.Add(item);
        }

        // ⚠ DER GRUND STEHT DORT, WO DIE FRAGEN FEHLEN. Ohne diesen Eintrag
        //    faellt das Menue bei einem Abruffehler stumm auf die drei
        //    eingebauten Fragen zurueck, und der Benutzer haelt sie fuer seine
        //    Liste – drei Meldungen und drei Runden Ratens lang genau so
        //    passiert (2026-09-15).
        //
        //    Ein Klick versucht es erneut: der haeufigste Fall ist ein
        //    Netzhaenger beim Start, und dann ist die Liste einen Klick
        //    entfernt statt einen Programmneustart.
        if (_fragenFehler is not null)
        {
            _promptMenu.Items.Add(new ToolStripSeparator());
            var warn = new ToolStripMenuItem(Texte.FragenFehlen + " " + _fragenFehler)
            {
                ForeColor = Color.Firebrick,
            };
            warn.Click += async (_, _) => await FragenNachladenAsync().ConfigureAwait(true);
            _promptMenu.Items.Add(warn);
        }

        // ⚠ EINE NEUERE FASSUNG LIEGT VOR, ABER DIESE ANWENDUNG DARF SIE NICHT
        //    SELBST HOLEN (Start von einer Netzfreigabe, 2026-09-22).
        //
        //    Ohne diese Zeile waere das Abschalten STILL: der Benutzer
        //    arbeitete monatelang mit einer alten Fassung, und die einzige Spur
        //    waere ein Rueckgabewert, den niemand liest – dieselbe Klasse wie
        //    der verschluckte Fragen-Fehlschlag darueber.
        //
        //    KEIN Klick-Zweig: hier gibt es nichts zu wiederholen. Den Stand
        //    auf der Freigabe erneuert der Administrator, und genau das sagt
        //    der Text.
        if (Update.Aktualisierung.NetzVersion.Length > 0)
        {
            _promptMenu.Items.Add(new ToolStripSeparator());
            _promptMenu.Items.Add(new ToolStripMenuItem(string.Format(
                Texte.UpdateNetzfreigabe,
                Update.Aktualisierung.NetzVersion,
                Update.Aktualisierung.EigeneAnzeige))
            {
                ForeColor = Color.Firebrick,
                Enabled = false,
            });
        }

        _promptMenu.Items.Add(new ToolStripSeparator());

        var copyItem = new ToolStripMenuItem(Texte.BildKopieren);
        copyItem.Click += OnCopyImageClicked;
        _promptMenu.Items.Add(copyItem);

        var saveItem = new ToolStripMenuItem(Texte.BildSpeichern);
        saveItem.Click += OnSaveImageClicked;
        _promptMenu.Items.Add(saveItem);

        // The tray icon lives in the Windows 11 overflow flyout by default, so for most
        // users this popup is the only part of the app they ever see. Settings has to be
        // reachable from here or it is effectively missing.
        _promptMenu.Items.Add(new ToolStripSeparator());

        var settingsItem = new ToolStripMenuItem(Texte.Einstellungen);
        settingsItem.Click += (_, _) => ShowSettings();
        _promptMenu.Items.Add(settingsItem);

        // ⚠ HIER STAND "Exit AI Mouse" – das BEENDETE die Anwendung. In einem
        // Menue, das nach einem versehentlich aufgezogenen Rahmen aufgeht, ist
        // das der falsche Eintrag an der gefaehrlichsten Stelle: direkt unter
        // den Fragen, einen Fehlklick entfernt. Wer abbrechen will, will das
        // Menue los – nicht das Programm.
        //
        // Beendet wird ueber das Tray-Symbol (dort steht "Beenden"). Das ist
        // die einzige Stelle, an der die Zusage "alles ist an beiden Stellen
        // erreichbar" bewusst nicht gilt.
        var abbrechenItem = new ToolStripMenuItem(Texte.Abbrechen);
        abbrechenItem.Click += (_, _) => DiscardPendingCapture();
        _promptMenu.Items.Add(abbrechenItem);
    }

    /// <summary>Beim Start anmelden und die Fragen holen.
    ///
    /// ⚠ AUSDRUECKLICHE VORGABE (2026-09-09): "Die Anwendung muss das beim
    /// Start laden." Vorher passierte die Anmeldung erst beim ERSTEN Rahmen –
    /// mitten in der Geste, mit einem Dialog ueber dem gerade markierten
    /// Bildschirmausschnitt, und das Menue trug bis dahin die Vorgabeliste
    /// statt der eigenen Fragen.
    ///
    /// Es wird NICHT gewartet: die Anwendung ist sofort benutzbar, und wer die
    /// Anmeldung wegklickt, wird beim ersten Rahmen erneut gefragt (der Weg
    /// ueber `SicherstellenAngemeldetAsync` bleibt unveraendert). Ein
    /// blockierender Start waere bei einem Autostart-Eintrag genau das
    /// Verhalten, das niemand will.
    /// </summary>
    /// <summary>Mit den im Einstellungsdialog eingegebenen Daten anmelden.
    ///
    /// Danach werden Sitzung und Fragen gemerkt – derselbe Weg wie nach der
    /// Anmeldemaske, nur ohne zweites Fenster.
    /// </summary>
    private async Task AnmeldenMitKennwortAsync(string benutzer, string kennwort)
    {
        try
        {
            using var cts = new CancellationTokenSource(TimeSpan.FromMinutes(2));
            try
            {
                await _client.AnmeldenAsync(benutzer, kennwort, string.Empty, cts.Token)
                    .ConfigureAwait(true);
            }
            catch (TotpNoetigException)
            {
                // Den Einmal-Code kann nur die Oberflaeche erfragen.
                (_, _, string code) = FrageAnmeldung(_settings, totpNoetig: true,
                                                        benutzer: benutzer);
                if (code.Length == 0) { return; }
                await _client.AnmeldenAsync(benutzer, kennwort, code, cts.Token)
                    .ConfigureAwait(true);
            }
            ConfigStore.SaveToken(_client.Token);
            await FragenNachladenAsync().ConfigureAwait(true);
            _trayIcon.ShowBalloonTip(3000, Texte.Marke, Texte.Angemeldet, ToolTipIcon.Info);
        }
        catch (IdpErforderlichException)
        {
            // Der Server nimmt fuer die AI-Maus nur das Firmenkonto an
            // (2026-11-27): statt eines Fehlers gleich die Maske mit dem Knopf.
            await MaskeNachEinstellungenAsync().ConfigureAwait(true);
        }
        catch (Exception ex)
        {
            // Der Grund gehoert dem Benutzer: er hat gerade Zugangsdaten
            // eingegeben und muss wissen, ob sie stimmen.
            ShowTrayError(ex.Message);
        }
    }

    /// <summary>Firmenkonto-Anmeldung aus dem Einstellungsdialog. Scheitert sie,
    /// oeffnet sich die Anmeldemaske mit dem Grund und offenem Notweg – genau
    /// wie nach einem Fehlschlag aus der Maske selbst.</summary>
    private async Task FirmenkontoNachEinstellungenAsync()
    {
        try
        {
            await FirmenkontoAnmeldenAsync(CancellationToken.None).ConfigureAwait(true);
        }
        catch (VisionException ex)
        {
            try
            {
                await MaskeAnmeldenAsync(CancellationToken.None, ex.Message, kennwortOffen: true)
                    .ConfigureAwait(true);
            }
            catch (Exception ex2)
            {
                ShowTrayError(ex2.Message);
            }
        }
        catch (Exception ex)
        {
            ShowTrayError(ex.Message);
        }
    }

    /// <summary>IdP-Stand fuer eine im Einstellungsdialog EINGETRAGENE Adresse.
    /// Gleiche Adresse = laufender Client; sonst ein Wegwerf-Client, der nur
    /// den oeffentlichen Status-Endpunkt fragt (keine Sitzung, kein Token).</summary>
    private async Task<IdpStatus> IdpStatusFuerAsync(string basis, CancellationToken ct)
    {
        if (string.Equals(basis, EndpointResolver.Basis(_settings.Endpoint),
                          StringComparison.OrdinalIgnoreCase))
        {
            return await _client.IdpStatusAsync(ct).ConfigureAwait(true);
        }
        using var probe = new JarvisClient(new AppSettings { Endpoint = basis });
        return await probe.IdpStatusAsync(ct).ConfigureAwait(true);
    }

    /// <summary>Maske nach dem Einstellungsdialog; Fehler gehen in die Sprechblase.</summary>
    private async Task MaskeNachEinstellungenAsync()
    {
        try
        {
            await MaskeAnmeldenAsync(CancellationToken.None).ConfigureAwait(true);
        }
        catch (Exception ex)
        {
            ShowTrayError(ex.Message);
        }
    }

    private async Task StartAnmeldungAsync()
    {
        try
        {
            // Ohne Serveradresse waere die Anmeldemaske eine Sackgasse – dann
            // gehoert zuerst der Einstellungsdialog geoeffnet, und das
            // entscheidet der Benutzer selbst.
            // ⚠ BEIM ERSTEN START FUEHRT DER WEG IN DIE EINSTELLUNGEN, nicht in
            // eine eigene Anmeldemaske (Vorgabe 2026-09-09, zweite
            // Aufforderung). Dort stehen Serveradresse, Benutzer und Kennwort
            // beieinander – und dorthin geht ein Benutzer auch spaeter, wenn
            // sich etwas aendert. Zwei Masken fuer dieselbe Sache waeren zwei
            // Orte, an denen man suchen muss.
            if (!ConfigStore.Eingerichtet())
            {
                ShowSettings();
                return;
            }

            // Ist eine Sitzung gemerkt, werden nur die Fragen geholt. Ein 401
            // dabei leert das Token im Client (`FragenAsync`) – dann gilt die
            // Sitzung als abgelaufen und es geht unten weiter wie ohne.
            if (_client.Angemeldet)
            {
                await FragenNachladenAsync().ConfigureAwait(true);
                if (_client.Angemeldet)
                {
                    return;
                }
            }

            // ⚠ OHNE GUELTIGE SITZUNG ERSCHEINT DIE ANMELDEMASKE SCHON BEIM
            // START (Vorgabe 2026-11-11: Anmeldebildschirm anzeigen, Fokus auf
            // dem Eingabefeld). Bietet der Server das Firmenkonto (IdP) an,
            // steht dessen Knopf oben in der Maske – der Browser wird aber
            // NIE von selbst geoeffnet: das waere bei jedem Windows-Start ein
            // fremdes Fenster, ohne dass der Benutzer etwas getan hat.
            //
            // DERSELBE Weg wie beim ersten Rahmen: Maske, Firmenkonto oder
            // Kennwort samt Einmal-Code, Benutzer und Sitzung merken, Fragen
            // holen. Kein Zeitlimit-Token: es liefe weiter, waehrend der
            // Benutzer tippt; die HTTP-Aufrufe haben ihr eigenes Zeitlimit.
            //
            // Die laufende Aufgabe wird gemerkt, damit ein Rahmen, der
            // waehrend der offenen Maske aufgezogen wird, auf SIE wartet statt
            // eine zweite Maske zu oeffnen (`SicherstellenAngemeldetAsync`).
            _startAnmeldung = SicherstellenAngemeldetAsync(CancellationToken.None);
            await _startAnmeldung.ConfigureAwait(true);
        }
        catch (Exception ex)
        {
            // Bis zur Maske bleibt es still (Netz, Serverauskunft – ein
            // Fehlerfenster beim Windows-Start waere Stoerung). Was HIER
            // ankommt, stammt aus der Anmeldung mit eingegebenem Kennwort: der
            // Benutzer muss erfahren, ob es stimmte. Der naechste Rahmen
            // fragt erneut.
            ShowTrayError(ex.Message);
        }
    }

    /// <summary>Die Anmeldung, die <see cref="StartAnmeldungAsync"/> angestossen
    /// hat – solange sie laeuft (Maske offen), wartet ein Rahmen auf sie.</summary>
    private Task<bool>? _startAnmeldung;

    private ContextMenuStrip BuildTrayMenu()
    {
        var menu = new ContextMenuStrip();

        var settings = new ToolStripMenuItem(Texte.Einstellungen);
        settings.Click += (_, _) => ShowSettings();

        // ⚠ "Edit prompts.json" IST ENTFALLEN. Die Fragen liegen seit dem
        // 2026-09-09 auf dem Server und werden im Portal gepflegt (Kachel
        // "AI Mouse"); ein Menuepunkt, der eine Datei oeffnet, die es nicht
        // mehr gibt, waere die Sorte Text, die einen Benutzer suchen schickt.


        var exit = new ToolStripMenuItem(Texte.Beenden);
        exit.Click += (_, _) => ExitThread();

        menu.Items.AddRange([settings, new ToolStripSeparator(), exit]);
        return menu;
    }

    private async void OnDragCompleted(Rectangle bounds)
    {
        _overlay.EndSelection();

        DiscardPendingCapture();

        if (bounds.Width < ScreenCapture.MinimumEdge || bounds.Height < ScreenCapture.MinimumEdge)
        {
            return;
        }

        // The overlay window is hidden but the desktop underneath has not necessarily
        // repainted yet — capturing immediately would bake the dimming into the image.
        await Task.Delay(OverlayRepaintDelayMs).ConfigureAwait(true);

        try
        {
            _pendingCapture = ScreenCapture.Capture(bounds);
        }
        catch (Exception ex)
        {
            ShowTrayError(Texte.AufnahmeFehler + ex.Message);
            return;
        }

        if (_pendingCapture is null)
        {
            return;
        }

        _promptChosen = false;

        NativeMethods.SetForegroundWindow(_owner.Handle);
        _promptMenu.Show(MenuePunkt(Cursor.Position));
    }

    /// <summary>Wo das Fragen-Menue aufgeht: am Mauspunkt, und zwar auf DEM
    /// Bildschirm, auf dem die Maus steht.
    ///
    /// ⚠ NICHT `Show(Cursor.Position)` ALLEIN – gemeldet 2026-10-30: „das Menue
    /// oeffnet sich bei mehreren Bildschirmen nicht auf dem, auf dem die Maus
    /// gerade ist". WinForms legt das Menue mit der linken oberen Ecke auf den
    /// Punkt und waehlt den Bildschirm danach ueber `Screen.FromRectangle` –
    /// also den, auf dem der GROESSERE Teil des Menue-Rechtecks liegt, nicht
    /// den unter der Maus. Endet die Auswahl nahe am Rand zum Nachbarschirm,
    /// ragt das Menue mehrheitlich hinueber und wird dort hineingeschoben.
    /// Deshalb wird hier vorher geklappt wie bei Windows (links/oben vom
    /// Punkt, wenn rechts/unten der Platz fehlt) und in den Arbeitsbereich
    /// des Maus-Bildschirms geklemmt: liegt das Rechteck ganz darin, findet
    /// `FromRectangle` keinen anderen mehr.</summary>
    private Point MenuePunkt(Point maus)
    {
        _promptMenu.PerformLayout();
        Size groesse = _promptMenu.GetPreferredSize(Size.Empty);
        Rectangle bereich = Screen.FromPoint(maus).WorkingArea;

        int x = maus.X + groesse.Width <= bereich.Right ? maus.X : maus.X - groesse.Width;
        int y = maus.Y + groesse.Height <= bereich.Bottom ? maus.Y : maus.Y - groesse.Height;

        x = Math.Clamp(x, bereich.Left, Math.Max(bereich.Left, bereich.Right - groesse.Width));
        y = Math.Clamp(y, bereich.Top, Math.Max(bereich.Top, bereich.Bottom - groesse.Height));
        return new Point(x, y);
    }

    /// <summary>Zeigt einen Dialog auf dem Bildschirm, auf dem die Maus steht.
    ///
    /// ⚠ BESITZER IST <see cref="_owner"/>, UND DER STEHT BEI (-32000, -32000).
    /// Gemeldet 2026-10-30 (zusammen mit dem Fragen-Menue): Einstellungen,
    /// Anmeldung, Speichern-Dialog und Update-Frage gingen auf einem anderen
    /// Bildschirm auf. `CenterScreen` mit Besitzer zentriert auf
    /// `Screen.FromControl(Besitzer)`, und MessageBox wie Datei-Dialog richten
    /// sich ebenfalls nach dem Besitzer – fuer ein Fenster ausserhalb aller
    /// Bildschirme liefert Windows den NAECHSTGELEGENEN, also meist den
    /// linken oberen, unabhaengig davon, wo die Maus ist.
    ///
    /// Deshalb wird der Besitzer fuer die Dauer des Dialogs in die Mitte des
    /// Arbeitsbereichs unter der Maus gesetzt und danach zurueck. Er bleibt
    /// dabei unsichtbar und durchklickbar (1×1, Deckkraft 0). Ein Eingriff
    /// an EINER Stelle statt in jedem Dialog: so trifft er auch die
    /// System-Dialoge, deren Lage sich gar nicht setzen laesst.</summary>
    private T AufBildschirmDerMaus<T>(Func<T> zeigen)
    {
        Rectangle bereich = Screen.FromPoint(Cursor.Position).WorkingArea;
        _owner.Location = new Point(bereich.Left + bereich.Width / 2,
                                    bereich.Top + bereich.Height / 2);
        try
        {
            return zeigen();
        }
        finally
        {
            if (!_owner.IsDisposed)
            {
                _owner.Location = OwnerVersteck;
            }
        }
    }

    private void OnReplayFailed(string message)
    {
        DateTime now = DateTime.UtcNow;

        if (now - _lastReplayWarningUtc < TimeSpan.FromSeconds(30))
        {
            return;
        }

        _lastReplayWarningUtc = now;
        ShowTrayError(message);
    }

    private void OnPromptMenuClosed(object? sender, ToolStripDropDownClosedEventArgs e)
    {
        // Item handlers run after this event, so the capture may only be released
        // once we know nothing claimed it.
        BeginInvokeOnOwner(() =>
        {
            if (!_promptChosen)
            {
                DiscardPendingCapture();
            }
        });
    }

    private async void OnPromptItemClicked(object? sender, EventArgs e)
    {
        if (sender is not ToolStripMenuItem { Tag: PromptItem prompt })
        {
            return;
        }

        Bitmap? capture = TakePendingCapture();
        if (capture is null)
        {
            return;
        }

        var cts = new CancellationTokenSource();
        var window = new ResultWindow(prompt.Title, cts);
        window.PositionNear(Cursor.Position);
        window.Show();

        try
        {
            // ⚠ HIER STAND `using (capture)` – das Bitmap war unmittelbar nach
            //    dem Umwandeln weg. Seit dem Kopier-Knopf im Antwortfenster
            //    (Vorgabe 2026-09-10) wird es dort noch gebraucht, also geht
            //    das EIGENTUM an das Fenster ueber; freigegeben wird es beim
            //    Schliessen. Uebergeben wird VOR der Anfrage: sie dauert, und
            //    der Ausschnitt ist auch dann etwas wert, wenn sie scheitert.
            window.BildUebernehmen(capture);
            string dataUri = ScreenCapture.ToDataUri(capture);

            // Anmelden, falls noch keine Sitzung steht. Das Fenster steht
            // dabei schon offen und zeigt den Wartezustand – ohne das saehe
            // der Benutzer nach dem Aufziehen des Rahmens erst einmal nichts.
            if (!_client.Angemeldet && !await SicherstellenAngemeldetAsync(cts.Token).ConfigureAwait(true))
            {
                if (!window.IsDisposed) { window.ShowError(Texte.AnmeldungFehlt); }
                return;
            }

            await AuswertenUndZeigenAsync(window, prompt, dataUri, cts.Token)
                .ConfigureAwait(true);
        }
        catch (OperationCanceledException)
        {
            // Window closed while the request was running.
        }
        catch (AnmeldungNoetigException)
        {
            // Das Token ist abgelaufen. EINMAL neu anmelden und den Lauf
            // wiederholen - eine Fehlermeldung waere hier eine Zumutung: der
            // Benutzer hat den Rahmen bereits aufgezogen, und die Sitzung
            // laeuft im Hintergrund ab, ohne dass er etwas falsch gemacht hat.
            try
            {
                if (await SicherstellenAngemeldetAsync(cts.Token).ConfigureAwait(true))
                {
                    // DERSELBE Helfer wie im Hauptweg – Hinweis "Nachgeschlagen"
                    // und Ergebnisbild gibt es damit auch nach einer abgelaufenen
                    // Sitzung (siehe Docstring von AuswertenUndZeigenAsync).
                    await AuswertenUndZeigenAsync(
                        window, prompt, ScreenCapture.ToDataUri(capture), cts.Token)
                        .ConfigureAwait(true);
                }
                else if (!window.IsDisposed)
                {
                    window.ShowError(Texte.AnmeldungFehlt);
                }
            }
            catch (Exception zweit)
            {
                if (!window.IsDisposed) { window.ShowError(zweit.Message); }
            }
        }
        catch (Exception ex) when (ex is VisionException or IOException)
        {
            if (!window.IsDisposed)
            {
                window.ShowError(ex.Message);
            }
        }
        catch (Exception ex)
        {
            if (!window.IsDisposed)
            {
                window.ShowError($"{ex.GetType().Name}: {ex.Message}");
            }
        }
    }

    /// <summary>Wertet aus und zeigt Antwort, Hinweis und Bild im Fenster.
    ///
    /// ⚠ EIN HELFER FUER HAUPTWEG UND WIEDERHOLUNG NACH 401 (Code-Review
    /// 2026-10-18). Bis dahin stand der Ablauf zweimal in
    /// <see cref="OnPromptItemClicked"/>, und die Kopie im Wiederholungsweg
    /// liess den Hinweis "Nachgeschlagen: …" weg: dieselbe Antwort sagte je
    /// nach Zufall der Sitzungsdauer, was der Lauf nachschlagen durfte – oder
    /// eben nicht. Zwei Kopien fuer eine Zusage laufen auseinander; eine
    /// Stelle kann das nicht.
    ///
    /// Ausnahmen (auch <see cref="AnmeldungNoetigException"/>) gehen
    /// unveraendert an den Aufrufer – der entscheidet, ob neu angemeldet wird.
    /// </summary>
    private async Task AuswertenUndZeigenAsync(ResultWindow window, PromptItem prompt,
                                               string dataUri, CancellationToken ct)
    {
        var bereiche = new List<string>();
        MausAntwort ergebnis = await _client.AnalysierenAsync(
            prompt.Prompt, dataUri, bereiche, ct).ConfigureAwait(true);

        // WAS DER LAUF DURFTE, gehoert zur Antwort. Ohne diese Zeile ist
        // eine Antwort mit nachgeschlagenem Hintergrund von einer ohne
        // nicht zu unterscheiden - und genau das muss ein Mensch wissen,
        // der den Text gleich weiterverwendet.
        string answer = ergebnis.Text;
        if (bereiche.Count > 0)
        {
            answer += "\n\n— " + Texte.Nachgeschlagen + string.Join(", ", bereiche);
        }

        if (window.IsDisposed)
        {
            return;
        }

        window.ShowAnswer(answer, _settings.CopyResultToClipboard);

        // Das Bild NACH dem Text – und in BEIDEN Wegen, sonst gibt es es nur
        // bei einer Sitzung, die zufaellig noch gilt.
        await ErgebnisBildZeigenAsync(window, ergebnis.BildUrl, ct)
            .ConfigureAwait(true);
    }

    /// <summary>Holt ein vom Lauf erzeugtes Bild nach und zeigt es an.
    ///
    /// ⚠ NACH <c>ShowAnswer</c> UND NICHT DAVOR. Der Text ist fertig und soll
    /// sofort dastehen; das Bild sind je nach Ausschnitt ein paar hundert
    /// Kilobyte ueber dieselbe Leitung. Wer darauf wartet, bevor er den Text
    /// zeigt, laesst den Benutzer ohne Grund vor einem leeren Fenster sitzen –
    /// dieselbe Regel wie "eine Liste wartet nie auf eine schmueckende
    /// Anfrage".
    ///
    /// Eine leere Adresse ist der REGELFALL (es wurde kein Bild erzeugt) und
    /// bewirkt nichts. Ein FEHLSCHLAG beim Holen wird dagegen GEMELDET: der
    /// Antworttext kuendigt das Bild an, und darunter nichts vorzufinden ist
    /// von einem kaputten Fenster nicht zu unterscheiden.
    /// </summary>
    private async Task ErgebnisBildZeigenAsync(ResultWindow window, string bildUrl,
                                               CancellationToken ct)
    {
        if (string.IsNullOrEmpty(bildUrl) || window.IsDisposed)
        {
            return;
        }

        window.KopfHinweis(Texte.BildWirdGeholt, fehler: false);
        byte[]? daten = await _client.BildHolenAsync(bildUrl, ct).ConfigureAwait(true);
        if (window.IsDisposed)
        {
            return;
        }

        if (daten is null)
        {
            window.KopfHinweis(Texte.BildNichtGeholt, fehler: true);
            return;
        }

        window.BildAnzeigen(daten);
    }

    private void OnCopyImageClicked(object? sender, EventArgs e)
    {
        using Bitmap? capture = TakePendingCapture();
        if (capture is null)
        {
            return;
        }

        // ⚠ DERSELBE WEG WIE IM ANTWORTFENSTER (`Ui.Zwischenablage`). Hier
        //    stand ein eigenes `SetImage` samt eigenem `catch`; seit es den
        //    Kopier-Knopf im Fenster gibt (2026-09-10), waeren das zwei
        //    Fassungen fuer dieselbe Sache.
        if (Zwischenablage.BildSetzen(capture) is { } fehler)
        {
            ShowTrayError(fehler);
        }
    }

    private void OnSaveImageClicked(object? sender, EventArgs e)
    {
        using Bitmap? capture = TakePendingCapture();
        if (capture is null)
        {
            return;
        }

        using var dialog = new SaveFileDialog
        {
            Filter = Texte.PngFilter,
            FileName = $"ai-mouse-{DateTime.Now:yyyyMMdd-HHmmss}.png",
            InitialDirectory = ConfigStore.BaseDirectory,
        };

        if (AufBildschirmDerMaus(() => dialog.ShowDialog(_owner)) != DialogResult.OK)
        {
            return;
        }

        try
        {
            File.WriteAllBytes(dialog.FileName, ScreenCapture.ToPng(capture));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            ShowTrayError(Texte.SpeichernFehler + ex.Message);
        }
    }

    /// <summary>Hands ownership of the pending capture to the caller.</summary>
    private Bitmap? TakePendingCapture()
    {
        _promptChosen = true;
        Bitmap? capture = _pendingCapture;
        _pendingCapture = null;
        return capture;
    }

    private void DiscardPendingCapture()
    {
        _pendingCapture?.Dispose();
        _pendingCapture = null;
    }

    private void ShowSettings()
    {
        if (_settingsWindow is { IsDisposed: false })
        {
            _settingsWindow.Activate();
            return;
        }

        using var dialog = new SettingsWindow(_settings, TestConnectionAsync, IdpStatusFuerAsync);
        _settingsWindow = dialog;

        // The popup that launched this has no foreground window of its own.
        NativeMethods.SetForegroundWindow(_owner.Handle);

        try
        {
            if (AufBildschirmDerMaus(() => dialog.ShowDialog(_owner)) != DialogResult.OK)
            {
                return;
            }

            if (ConfigStore.SaveSettings(dialog.Result) is { } error)
            {
                ShowTrayError(error);
                return;
            }

            ApplySettings(dialog.Result);
            _trayIcon.ShowBalloonTip(3000, Texte.Marke, Texte.Gespeichert, ToolTipIcon.Info);

            // ⚠ MIT KENNWORT WIRD ANGEMELDET (Vorgabe 2026-09-09: die
            // Zugangsdaten gehoeren in diesen Dialog). LEER heisst
            // ausdruecklich „nicht anmelden" – sonst wuerde jedes Speichern
            // einer Kleinigkeit die Sitzung wegwerfen.
            //
            // Nicht abgewartet: der Dialog soll sich schliessen, nicht
            // sekundenlang stehen bleiben. Das Ergebnis meldet die Anwendung
            // ueber die Sprechblase.
            if (dialog.Firmenkonto)
            {
                // SSO-Knopf in den Einstellungen (2026-12-22): gespeichert ist
                // schon, jetzt dieselbe Anmeldung wie aus der Maske.
                _ = FirmenkontoNachEinstellungenAsync();
            }
            else if (dialog.Kennwort.Length > 0)
            {
                _ = AnmeldenMitKennwortAsync(dialog.Result.Benutzer, dialog.Kennwort);
            }
            else if (!_client.Angemeldet && !ConfigStore.Eingerichtet())
            {
                // Nur die Adresse eingetragen, noch nie angemeldet: das ist der
                // Weg des Firmenkontos (dort gibt es keinen Benutzernamen
                // einzutragen). Die Maske bietet den Knopf an; ohne IdP ist es
                // die gewohnte Kennwortmaske.
                _ = MaskeNachEinstellungenAsync();
            }
        }
        finally
        {
            _settingsWindow = null;
        }
    }

    /// <summary>
    /// Exercises the exact path a real capture takes — same endpoint, same model, same
    /// multimodal payload shape — so a green result means captures will work, not merely
    /// that the port is open.
    /// </summary>
    private async Task<string> TestConnectionAsync(AppSettings settings, string benutzer,
                                                   string kennwort, CancellationToken cancellationToken)
    {
        // ⚠ WER SICH HIER ANMELDET, IST DANACH ANGEMELDET. Eine erste Fassung
        // benutzte IMMER einen Wegwerf-Client (`using var`), und dessen Token
        // starb mit ihm: der Benutzer gab Kennwort und Einmal-Code ein, bekam
        // "Verbindung steht" – und wurde beim naechsten Rahmen erneut gefragt
        // (gemeldet am 2026-09-09).
        //
        // Getestet wird die EINGETIPPTE Adresse. Stimmt sie mit der laufenden
        // ueberein, ist die Sitzung auch fuer den echten Client gueltig und
        // wird uebernommen. Bei einer ANDEREN Adresse bleibt es beim
        // Wegwerf-Client – das Token gehoert dort einem anderen Server.
        bool gleicheAdresse = string.Equals(
            EndpointResolver.Basis(settings.Endpoint),
            EndpointResolver.Basis(_settings.Endpoint),
            StringComparison.OrdinalIgnoreCase);

        // ⚠ DIE EINGETIPPTEN DATEN NEHMEN, NICHT NEU FRAGEN (2026-09-09
        // gemeldet). Sie stehen im Dialog, aus dem dieser Test gestartet
        // wurde – ein zweites Fenster daneben ist eine Zumutung.
        //
        // Ohne Kennwort wird NICHT gefragt: dann ist der Test die Probe, ob
        // die LAUFENDE Sitzung noch traegt. Das ist der haeufigere Fall (man
        // aendert eine Kleinigkeit und drueckt "Verbindung testen").
        string totp = string.Empty;
        if (benutzer.Length == 0)
        {
            throw new VisionException(Texte.AnmeldungFehlt);
        }
        if (kennwort.Length == 0)
        {
            if (!gleicheAdresse || !_client.Angemeldet)
            {
                // Bei fremder Adresse oder ohne Sitzung gibt es nichts zu
                // pruefen – und raten waere schlechter als eine klare Absage.
                throw new VisionException(Texte.KennwortFehlt);
            }
            await _client.FragenAsync(cancellationToken).ConfigureAwait(true);
            return Texte.VerbindungOk;
        }

        // try/finally, damit der Client auch bei einem Anmeldefehler freigegeben
        // wird – der Fehler fliegt bewusst weiter, der Dialog zeigt ihn an.
        var probeClient = new JarvisClient(settings);
        try
        {
            try
            {
                await probeClient.AnmeldenAsync(benutzer, kennwort, totp, cancellationToken)
                    .ConfigureAwait(true);
            }
            catch (TotpNoetigException)
            {
                (_, _, string code) = FrageAnmeldung(settings, totpNoetig: true, benutzer: benutzer);
                await probeClient.AnmeldenAsync(benutzer, kennwort, code, cancellationToken)
                    .ConfigureAwait(true);
            }

            // Die Sitzung uebernehmen und den Benutzernamen merken – sonst war
            // die Anmeldung von eben umsonst.
            if (gleicheAdresse)
            {
                _client.SitzungUebernehmen(probeClient);
                // Die Fragen des Benutzers gleich mitholen: er ist jetzt
                // angemeldet, und beim ersten Rahmen soll SEIN Menue stehen.
                _ = FragenNachladenAsync();
            }
            if (!string.Equals(_settings.Benutzer, benutzer, StringComparison.Ordinal))
            {
                _settings.Benutzer = benutzer;
                try { ConfigStore.SaveSettings(_settings); } catch (Exception) { }
            }
        }
        finally
        {
            probeClient.Dispose();
        }

        // Ein Probebild schicken wir NICHT mehr. Frueher war das noetig, weil
        // die Anwendung selbst Modell und Endpunkt waehlte und ein offener Port
        // nichts ueber die Bildfaehigkeit sagte. Jetzt entscheidet der Server:
        // eine gelungene Anmeldung heisst, dass Adresse, Zertifikat und
        // Freigabe stimmen - und ein echter Modellaufruf kostet hier Tokens
        // fuer eine Frage, die er nicht mehr beantwortet.
        return benutzer;
    }

    /// <summary>A small but non-degenerate image; some servers reject 1×1 payloads.</summary>
    private static Bitmap CreateProbeImage()
    {
        var probe = new Bitmap(64, 64);

        using (Graphics g = Graphics.FromImage(probe))
        {
            g.Clear(Color.White);
            using var brush = new SolidBrush(Color.Black);
            g.FillEllipse(brush, 16, 16, 32, 32);
        }

        return probe;
    }

    /// <summary>Anmeldemaske mit Firmenkonto-Knopf. <c>Firmenkonto = true</c>:
    /// der Benutzer will ueber den IdP anmelden. Benutzer leer = abgebrochen.</summary>
    private (bool Firmenkonto, string Benutzer, string Kennwort, string Totp) FrageAnmeldungMaske(
        AppSettings settings, IdpStatus idp, bool kennwortOffen, string hinweis)
    {
        using var dlg = new LoginWindow(settings, idp: idp, kennwortOffen: kennwortOffen,
                                        hinweis: hinweis);
        DialogResult r = AufBildschirmDerMaus(() => dlg.ShowDialog(_owner));
        if (r == DialogResult.Yes)
        {
            return (true, string.Empty, string.Empty, string.Empty);
        }
        return r == DialogResult.OK
            ? (false, dlg.Benutzer, dlg.Kennwort, dlg.Totp)
            : (false, string.Empty, string.Empty, string.Empty);
    }

    /// <summary>Anmeldung ueber das Firmenkonto im Systembrowser – danach wie
    /// nach der Kennwortanmeldung: Benutzer und Sitzung merken, Fragen holen.
    /// Wirft <see cref="VisionException"/> mit Klartext.</summary>
    private async Task FirmenkontoAnmeldenAsync(CancellationToken ct)
    {
        _trayIcon.ShowBalloonTip(5000, Texte.Marke, Texte.IdpWarten, ToolTipIcon.Info);
        string name = await _client.FirmenkontoAnmeldenAsync(IdpAnmeldung.BrowserOeffnen, ct)
            .ConfigureAwait(true);
        // Erst NACH der gelungenen Anmeldung schreiben (wie beim Kennwort).
        if (name.Length > 0 && !string.Equals(_settings.Benutzer, name, StringComparison.Ordinal))
        {
            _settings.Benutzer = name;
            try { ConfigStore.SaveSettings(_settings); } catch (Exception) { }
        }
        ConfigStore.SaveToken(_client.Token);
        await FragenNachladenAsync().ConfigureAwait(true);
        _trayIcon.ShowBalloonTip(3000, Texte.Marke, Texte.Angemeldet, ToolTipIcon.Info);
    }

    /// <summary>Fragt Anmeldedaten ab. Rueckgabe leer = abgebrochen.</summary>
    private (string, string, string) FrageAnmeldung(AppSettings settings,
                                                    bool totpNoetig = false,
                                                    string benutzer = "")
    {
        using var dlg = new LoginWindow(settings, totpNoetig, benutzer);
        return AufBildschirmDerMaus(() => dlg.ShowDialog(_owner)) == DialogResult.OK
            ? (dlg.Benutzer, dlg.Kennwort, dlg.Totp)
            : (string.Empty, string.Empty, string.Empty);
    }

    /// <summary>Stellt sicher, dass eine Sitzung steht. <c>false</c> = abgebrochen.
    ///
    /// Der zweistufige Fall (Einmal-Code) wird HIER aufgeloest und nicht im
    /// Client: nur die Oberflaeche kann nachfragen. Der Client sagt mit einem
    /// eigenen Ausnahmetyp, dass ein Code fehlt – eine Fehlermeldung
    /// "Anmeldung fehlgeschlagen" waere an dieser Stelle schlicht falsch.
    ///
    /// Der BENUTZERNAME wird nach einer gelungenen Anmeldung gemerkt, das
    /// Kennwort nie.
    /// </summary>
    private async Task<bool> SicherstellenAngemeldetAsync(CancellationToken ct)
    {
        if (_client.Angemeldet)
        {
            return true;
        }

        // ⚠ STEHT NOCH DIE MASKE VOM START OFFEN, wird auf sie gewartet – eine
        // zweite Maske daneben waere dieselbe Frage zweimal. Keine
        // Selbstblockade: der Start setzt das Feld erst, NACHDEM dieser Aufruf
        // seine Aufgabe zurueckgegeben hat.
        if (_startAnmeldung is { IsCompleted: false } laufend)
        {
            return await laufend.ConfigureAwait(true);
        }

        // ⚠ IST NOCH GAR NICHTS EINGERICHTET, gehoert der Benutzer in die
        // EINSTELLUNGEN und nicht in diese Maske: dort stehen Adresse,
        // Benutzer und Kennwort beieinander (Vorgabe 2026-09-09). Diese Maske
        // ist der Weg fuer die ABGELAUFENE Sitzung – da ist die Adresse
        // laengst bekannt, und nach ihr zu fragen waere Rauschen.
        if (!ConfigStore.Eingerichtet())
        {
            ShowSettings();
            return _client.Angemeldet;
        }

        return await MaskeAnmeldenAsync(ct).ConfigureAwait(true);
    }

    /// <summary>Die Anmeldemaske: Firmenkonto (IdP) oder – ohne IdP – Kennwort.
    /// <c>false</c> = abgebrochen.
    ///
    /// ⚠ EINE EIGENE METHODE, damit der Einstellungsdialog sie nach dem
    /// Speichern direkt rufen kann: wer sich NUR ueber das Firmenkonto anmeldet,
    /// traegt dort keinen Benutzernamen ein – `Eingerichtet()` bliebe falsch,
    /// und `SicherstellenAngemeldetAsync` schickte ihn immer wieder in die
    /// Einstellungen statt in die Maske mit dem Firmenkonto-Knopf.
    ///
    /// Scheitert die Firmenkonto-Anmeldung, erscheint die Maske ERNEUT – mit
    /// dem Grund oben und offenen Kennwortfeldern (Notweg, wie im Portal; der
    /// Server verlangt dort mit IdP immer den Einmal-Code, 2026-12-01). Weist
    /// er die Kennwortanmeldung mit <c>idp_erforderlich</c> ab (Konto ohne
    /// 2FA), kommt die Maske mit dem Knopf und dem Grund.
    /// </summary>
    private async Task<bool> MaskeAnmeldenAsync(CancellationToken ct, string hinweis = "",
                                                bool kennwortOffen = false)
    {
        IdpStatus idp = await _client.IdpStatusAsync(ct).ConfigureAwait(true);
        string benutzer, kennwort, totp;
        while (true)
        {
            (bool firmenkonto, benutzer, kennwort, totp) =
                FrageAnmeldungMaske(_settings, idp, kennwortOffen, hinweis);
            if (firmenkonto)
            {
                try
                {
                    await FirmenkontoAnmeldenAsync(ct).ConfigureAwait(true);
                    return true;
                }
                catch (VisionException ex)
                {
                    hinweis = ex.Message;
                    kennwortOffen = true;
                    continue;
                }
            }

            // Die Adresse wird hier NICHT abgefragt: sie steht in den
            // Einstellungen.
            if (benutzer.Length == 0)
            {
                return false;
            }

            try
            {
                try
                {
                    await _client.AnmeldenAsync(benutzer, kennwort, totp, ct).ConfigureAwait(true);
                }
                catch (TotpNoetigException)
                {
                    (_, _, string code) = FrageAnmeldung(_settings, totpNoetig: true, benutzer: benutzer);
                    if (code.Length == 0)
                    {
                        return false;
                    }
                    await _client.AnmeldenAsync(benutzer, kennwort, code, ct).ConfigureAwait(true);
                }
            }
            catch (IdpErforderlichException ex)
            {
                idp = new IdpStatus(true, idp.AdModus);
                kennwortOffen = false;
                hinweis = ex.Message;
                continue;
            }
            break;
        }

        // ⚠ ERST JETZT SCHREIBEN – nach der GELUNGENEN Anmeldung.
        // Eine Adresse, die nicht funktioniert, darf sich nicht festsetzen:
        // sonst traegt die Registry beim naechsten Start einen Tippfehler,
        // "Eingerichtet()" ist wahr, und die Maske fragt die Adresse nicht mehr
        // ab – der Benutzer kaeme aus der Lage nicht mehr heraus.
        _settings.Benutzer = benutzer;
        try { ConfigStore.SaveSettings(_settings); } catch (Exception) { }

        // Die Sitzung merken. NIE das Kennwort – das Token laeuft ab und ist
        // serverseitig entwertbar (Zwangsabmeldung), ein Kennwort waere beides
        // nicht. DPAPI bindet es an dieses Windows-Konto.
        ConfigStore.SaveToken(_client.Token);

        // ⚠ DIE FRAGEN DES BENUTZERS HOLEN – hier und nicht irgendwo sonst.
        // Sie liegen seit dem 2026-09-09 auf dem Server, und VOR der Anmeldung
        // gibt es sie nicht. Ohne diese Zeile stand im Menue dauerhaft die
        // eingebaute Vorgabeliste, und was jemand im Portal eintrug, tauchte
        // nie auf (gemeldet am 2026-09-09).
        //
        // AWAIT, nicht "fire and forget": der Aufrufer baut unmittelbar danach
        // das Menue bzw. wertet aus. Ein nebenherlaufender Abruf waere ein
        // Wettlauf, den der Benutzer als "die erste Frage fehlt noch" sieht.
        await FragenNachladenAsync().ConfigureAwait(true);
        return true;
    }

    /// <summary>Gespeicherter Text -> Taste. Ein UNBEKANNTER Wert ergibt
    /// <see cref="GestenTaste.Strg"/> und nicht <see cref="GestenTaste.Keine"/>:
    /// „keine" hiesse, dass Windows' Right-Drag blockiert bleibt, und das ist
    /// die schlechtere Halbfehlerstellung – ein Tippfehler in der Registry darf
    /// nicht stillschweigend eine Systemfunktion abschalten.</summary>
    /// <summary>Die EINE Stelle, an der die zwei Tastenfelder aufgeloest werden.
    ///
    /// ⚠ SIE SIND ENTGEGENGESETZT UND KOENNEN SICH WIDERSPRECHEN: eine
    /// Gestentaste heisst „der Rechtsklick gehoert der Anwendung, ausser mit
    /// dieser Taste"; `RightDragKey` heisst „die Geste nimmt jeden Klick,
    /// ausser mit dieser Taste". Beides gleichzeitig ergibt keinen Sinn –
    /// waere `RightDragKey` dann noch gesetzt, koennte dieselbe Taste beides
    /// bedeuten.
    ///
    /// Deshalb gewinnt die Gestentaste, und `Durchreichen` wird HIER
    /// abgeschaltet, nicht nur in der Oberflaeche gesperrt: sonst haenge das
    /// Verhalten daran, dass niemand die Registry von Hand anfasst.
    /// </summary>
    internal static (GestenTaste Geste, GestenTaste Durchreichen) TastenAus(AppSettings s)
    {
        GestenTaste geste = GestenTasteAus(s.GestureKey, GestenTaste.Keine);
        return geste == GestenTaste.Keine
            ? (GestenTaste.Keine, GestenTasteAus(s.RightDragKey))
            : (geste, GestenTaste.Keine);
    }

    /// <summary>Wert -> Taste. <paramref name="vorgabe"/> gilt fuer alles
    /// Unbekannte.
    ///
    /// ⚠ DIE VORGABE IST JE FELD EINE ANDERE, UND DAS IST KEIN VERSEHEN:
    ///   * `RightDragKey` faellt auf <c>Strg</c> – ein Tippfehler in der
    ///     Registry darf nicht stillschweigend Windows' Right-Drag abschalten.
    ///   * `GestureKey` faellt auf <c>Keine</c> – dort waere <c>Strg</c> die
    ///     falsche Richtung: ein unbekannter Wert wuerde die Geste ploetzlich
    ///     an eine Taste binden, und der Benutzer haette schlicht kein Lasso
    ///     mehr, ohne die Ursache sehen zu koennen.
    /// Beide Male faellt es auf das BISHERIGE Verhalten zurueck.
    /// </summary>
    private static GestenTaste GestenTasteAus(string? wert,
                                              GestenTaste vorgabe = GestenTaste.Strg) =>
        (wert ?? string.Empty).Trim().ToLowerInvariant() switch
        {
            "none" => GestenTaste.Keine,
            // ⚠ HIER STAND `"" => GestenTaste.Keine` – TOTER CODE, und fuer
            //   `RightDragKey` sogar die falsche Aussage: dort soll ein leerer
            //   Wert die Vorgabe (Strg) ergeben, nicht "keine Taste". Fuer
            //   `GestureKey` erledigt es der Vorgabe-Zweig ohnehin. Eine Zeile,
            //   deren Entfernen messbar nichts aendert, ist keine zweite
            //   Schranke – sie muss nur bei jeder Durchsicht mitgeprueft
            //   werden (dieselbe Lehre wie beim `IsFile`-Guertel in LinkZiel).
            "ctrl" => GestenTaste.Strg,
            "alt" => GestenTaste.Alt,
            "shift" => GestenTaste.Umschalt,
            _ => vorgabe,
        };

    /// <summary>Takes effect on the next capture; nothing needs restarting.</summary>
    private void ApplySettings(AppSettings settings)
    {
        bool adresseNeu = !string.Equals(_settings.Endpoint, settings.Endpoint,
                                         StringComparison.OrdinalIgnoreCase);
        _settings = settings;
        _hook.Threshold = settings.DragThreshold;
        (_hook.GesteVerlangt, _hook.Durchreichen) = TastenAus(settings);
        Texte.Anwenden(settings);

        // ⚠ DIE VERKNUEPFUNGEN WERDEN HIER NACHGEZOGEN, nicht im Dialog: er
        // liefert nur einen geprueften Wert, angewandt wird er vom Aufrufer –
        // dasselbe Muster wie beim Speichern selbst. Ein Fehlschlag ist KEIN
        // Grund, die uebrigen Einstellungen zu verwerfen: er betrifft nur den
        // Startweg, und der Benutzer muss ihn erfahren, statt sich zu wundern,
        // warum seine Tastenkombination nichts tut.
        if (Startwege.Anwenden(settings) is { } startFehler)
        {
            ShowTrayError(Texte.StartwegeFehler + startFehler);
        }

        // ⚠ BEI EINER NEUEN ADRESSE MUSS DIE SITZUNG WEG. Das Token gilt fuer
        // den alten Server; es weiterzubenutzen ergaebe einen 401, der wie ein
        // Serverfehler aussieht. Auch das Zeitlimit steckt im HttpClient, also
        // wird er ohnehin neu gebaut.
        JarvisClient alt = _client;
        _client = new JarvisClient(settings);
        // ⚠ DIE SITZUNG WIRD MITGENOMMEN, solange die Adresse dieselbe ist.
        // Eine erste Fassung liess sie fallen ("Preis des neuen Zeitlimits") –
        // das war eine schlechte Abwaegung: JEDES Speichern im
        // Einstellungsdialog, auch ein blosser Sprachwechsel, warf damit die
        // Anmeldung weg, und der naechste Rahmen fragte erneut nach dem
        // Kennwort (gemeldet am 2026-09-09).
        //
        // Bei GEAENDERTER Adresse bleibt sie bewusst weg: das Token gilt fuer
        // den alten Server.
        if (!adresseNeu)
        {
            _client.SitzungUebernehmen(alt);
        }
        else
        {
            // Die gemerkte Sitzung gehoert zum ALTEN Server – sie hier stehen
            // zu lassen hiesse, sie beim naechsten Start gegen den NEUEN zu
            // schicken: ein 401, der wie ein Serverfehler aussieht. Dasselbe
            // gilt fuer die Fragen: sie sind die des alten Kontos.
            ConfigStore.SaveToken(null);
            ConfigStore.SavePrompts([]);
        }
        alt.Dispose();
    }


    private void OpenInEditor(string path, Action createDefault)
    {
        try
        {
            if (!File.Exists(path))
            {
                createDefault();
            }

            Process.Start(new ProcessStartInfo(path) { UseShellExecute = true })?.Dispose();
        }
        catch (Exception ex)
        {
            ShowTrayError($"{Texte.OeffnenFehler}{Path.GetFileName(path)}: {ex.Message}");
        }
    }

    /// <summary>Holt die Fragen des angemeldeten Benutzers vom Server.
    ///
    /// Fehlertolerant: schlaegt der Abruf fehl, bleibt die zuletzt geholte
    /// Liste stehen (beim Erststart also die eingebauten). Ein leeres Menue
    /// nach einem Netzhaenger waere der schlechtere Ausgang – die Geste waere
    /// dann ohne jede Wirkung.
    /// </summary>
    private async Task FragenNachladenAsync()
    {
        if (!_client.Angemeldet)
        {
            return;
        }
        try
        {
            using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(20));
            List<PromptItem> neu = await _client.FragenAsync(cts.Token).ConfigureAwait(true);
            if (neu.Count > 0)
            {
                // Merken, damit sie beim naechsten Start sofort dastehen.
                ConfigStore.SavePrompts(neu);
                _prompts = neu;
                _fragenFehler = null;
                BuildPromptMenu();
            }
            else
            {
                // ⚠ AUCH DAS WAR STILL. Der Server hat geantwortet, aber nichts
                //    geliefert – der Benutzer sieht weiter die eingebauten drei
                //    und haelt sie fuer seine Liste.
                _fragenFehler = Texte.FragenLeer;
                BuildPromptMenu();
            }
        }
        catch (Exception ex)
        {
            // ⚠ HIER WAR ES KOMPLETT STILL – und genau das hat drei Runden
            //    Ratens gekostet (gemeldet 2026-09-15: „weiterhin OHNE das
            //    vollstaendige Fragen-Menue"). Schlaegt der Abruf fehl, faellt
            //    das Menue auf die DREI eingebauten Fragen zurueck, und die
            //    Anwendung sagte kein Wort dazu: weder der Benutzer noch ein
            //    Entwickler konnte den Grund sehen.
            //
            //    Ein Fehlerfenster beim Start waere weiterhin falsch – deshalb
            //    steht der Grund IM MENUE, dort wo die Fragen fehlen, und ein
            //    Klick versucht es erneut. Das ist dieselbe Regel wie ueberall
            //    in diesem Projekt: eine Absage ist eine AUSKUNFT.
            _fragenFehler = ex is AnmeldungNoetigException
                ? Texte.AnmeldungFehlt : Kurzgrund(ex);
            BuildPromptMenu();
        }

        // Gleicher Anlass, andere Aufgabe: nach einer neuen Fassung sehen.
        // ⚠ NICHT ABGEWARTET – Rueckfrage und Download (rund 66 MB) duerfen das
        // Fragenmenue nicht aufhalten. Ausgeloest wird hier, weil diese Stelle
        // GENAU DANN laeuft, wenn eine Sitzung existiert (beim Start mit
        // gemerktem Token und nach jeder Anmeldung).
        _ = AktualisierungPruefenAsync();
    }

    /// <summary>1 = eine Pruefung laeuft (samt offener Rueckfrage).</summary>
    private int _aktualisierungLaeuft;

    /// <summary>Prueft, ob der Server eine neuere Fassung fuehrt, fragt nach
    /// und tauscht sie im laufenden Betrieb aus.
    ///
    /// ⚠ DER BENUTZER WIRD GEFRAGT, BEVOR ETWAS GELADEN WIRD: der Neustart
    /// schliesst ein offenes Ergebnisfenster. Ablauf und Begruendung im Kopf
    /// von `Update/Aktualisierung.cs`.
    ///
    /// ⚠ NUR EINE PRUEFUNG ZUR ZEIT. Jeder Klick auf „Fragen erneut laden"
    /// laeuft hier vorbei – ohne Riegel stuenden zwei Rueckfragen
    /// uebereinander, und zwei Downloads tauschten dieselbe Datei.
    ///
    /// ⚠ WIRFT NIE. Ein Fehlschlag beim Pruefen oder Laden bleibt still: die
    /// Anwendung funktioniert ohne Update unveraendert weiter, und beim
    /// naechsten Anmelden wird es erneut versucht.
    /// </summary>
    private async Task AktualisierungPruefenAsync()
    {
        if (Interlocked.Exchange(ref _aktualisierungLaeuft, 1) != 0)
        {
            return;
        }

        try
        {
            if (!_client.Angemeldet)
            {
                return;
            }

            string serverVersion;
            using (var cts = new CancellationTokenSource(TimeSpan.FromMinutes(1)))
            {
                serverVersion = await _client.ServerVersionAsync(cts.Token)
                    .ConfigureAwait(false);
            }

            // ⚠ KEIN GEMEINSAMES ZEITLIMIT UEBER RUECKFRAGE UND DOWNLOAD: die
            //    Rueckfrage darf beliebig lange offen stehen. Ein Deckel ueber
            //    beides liefe ab, waehrend der Benutzer in der Mittagspause ist,
            //    und das „Ja" danach endete in einem abgebrochenen Download.
            //    Der Download hat sein eigenes Limit (`PaketAsync`, 10 min).
            string netzVorher = Aktualisierung.NetzVersion;
            string ergebnis = await Aktualisierung.PruefenUndHolenAsync(
                serverVersion,
                AktualisierungNachfragenAsync,
                t => _client.PaketAsync(t),
                CancellationToken.None).ConfigureAwait(false);

            if (ergebnis == Aktualisierung.Eingewechselt)
            {
                BeginInvokeOnOwner(NachAktualisierungNeuStarten);
                return;
            }

            // ⚠ DAS MENUE NEU BAUEN, WENN SICH DER HINWEIS GEAENDERT HAT
            //    (Review 2026-09-28 #14). `BuildPromptMenu` lief in
            //    `FragenNachladenAsync` VOR dieser Pruefung – `NetzVersion`
            //    wurde erst danach gesetzt, und der Hinweis "neue Version"
            //    erschien beim Start von einer Netzfreigabe praktisch nie.
            //    Nach `ConfigureAwait(false)` ist das hier nicht der
            //    UI-Thread, deshalb ueber den Besitzer.
            if (!string.Equals(netzVorher, Aktualisierung.NetzVersion, StringComparison.Ordinal))
            {
                BeginInvokeOnOwner(BuildPromptMenu);
            }
        }
        catch (Exception)
        {
            // Still. Siehe Docstring.
        }
        finally
        {
            Interlocked.Exchange(ref _aktualisierungLaeuft, 0);
        }
    }

    /// <summary>Die Rueckfrage vor dem Update – auf dem UI-Thread, abgewartet
    /// vom Hintergrund-Ablauf. Liefert <c>true</c> bei „Ja".
    ///
    /// ⚠ IM ZWEIFEL NEIN: ist das Besitzerfenster schon weg oder wirft der
    /// Dialog, wird NICHT aktualisiert. Ein Neustart ohne Zustimmung waere
    /// genau der Verlust, den die Rueckfrage verhindern soll.
    /// </summary>
    private Task<bool> AktualisierungNachfragenAsync(string zielVersion)
    {
        var antwort = new TaskCompletionSource<bool>(
            TaskCreationOptions.RunContinuationsAsynchronously);
        if (_owner.IsDisposed)
        {
            antwort.TrySetResult(false);
            return antwort.Task;
        }

        try
        {
            _owner.BeginInvoke(new Action(() =>
            {
                try
                {
                    NativeMethods.SetForegroundWindow(_owner.Handle);
                    DialogResult r = AufBildschirmDerMaus(() => MessageBox.Show(
                        _owner,
                        string.Format(Texte.UpdateFrage,
                            Aktualisierung.EigeneAnzeige, zielVersion),
                        Texte.UpdateTitel,
                        MessageBoxButtons.YesNo,
                        MessageBoxIcon.Information,
                        MessageBoxDefaultButton.Button1));
                    antwort.TrySetResult(r == DialogResult.Yes);
                }
                catch (Exception)
                {
                    antwort.TrySetResult(false);
                }
            }));
        }
        catch (Exception)
        {
            antwort.TrySetResult(false);
        }

        return antwort.Task;
    }

    /// <summary>Startet die soeben eingewechselte Fassung und beendet diese.
    /// Laeuft auf dem UI-Thread – dem, der die Einzelinstanz-Sperre haelt.
    ///
    /// ⚠ DIE REIHENFOLGE TRAEGT:
    ///   1. Tray-Symbol weg – ein hart beendeter Prozess raeumt es nicht ab,
    ///      und bis zum ersten Ueberfahren stuenden zwei Symbole da.
    ///   2. Sperre SCHLIESSEN (nicht nur freigeben, siehe
    ///      `Program.EinzelinstanzFreigeben`) – sonst haelt sich die neue
    ///      Fassung fuer einen Zweitstart und beendet sich wortlos.
    ///   3. Neue Fassung starten, dann SOFORT hart beenden (wie `os.Exit` im
    ///      STT-Support-Assistenten). Zu speichern gibt es nichts: die
    ///      Einstellungen schreibt der Dialog beim Speichern.
    ///
    /// Scheitert der Start, liegt die neue Fassung trotzdem schon an ihrem
    /// Platz – sie gilt dann ab dem naechsten Start von Hand. Diese Instanz
    /// holt sich die Sperre zurueck und laeuft weiter.
    /// </summary>
    private void NachAktualisierungNeuStarten()
    {
        _trayIcon.Visible = false;
        Program.EinzelinstanzFreigeben();

        if (Aktualisierung.NeueFassungStarten())
        {
            Prozessende.Hart(0);
        }

        Program.EinzelinstanzZurueckholen();
        _trayIcon.Visible = true;
        ShowTrayError(Texte.UpdateNeustartFehlt);
    }

    private void ShowTrayError(string message) => _trayIcon.ShowBalloonTip(5000, Texte.Marke, message, ToolTipIcon.Error);

    private void BeginInvokeOnOwner(Action action)
    {
        if (_owner.IsDisposed)
        {
            return;
        }

        _owner.BeginInvoke(action);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            // Zuerst: danach kann kein Rueckruf mehr auf Fenster zugreifen,
            // die eine Zeile spaeter verschwinden.
            Zweitstart.Aufraeumen();
            _hook.Dispose();
            _client.Dispose();
            DiscardPendingCapture();
            _trayIcon.Visible = false;

            // NotifyIcon does not own the icon it was handed.
            Icon? icon = _trayIcon.Icon;
            _trayIcon.Dispose();
            icon?.Dispose();
            _promptMenu.Dispose();
            _overlay.Dispose();
            _owner.Dispose();
        }

        base.Dispose(disposing);
    }
}
