using AiMouse.Configuration;
using AiMouse.Interop;
using AiMouse.Localization;
using AiMouse.Vision;

namespace AiMouse.Ui;

/// <summary>Anmeldemaske: Benutzername, Kennwort, bei Bedarf Einmal-Code.
///
/// ⚠ DIESES FENSTER IST DER GRUND, WARUM DIE MARKE IM PAKET STEHT. Es erscheint,
/// BEVOR es eine Sitzung gibt – ein Serverabruf erreicht es also nicht. Marke
/// und Akzentfarbe kommen deshalb aus der <c>settings.json</c>, die der Server
/// beim Herunterladen des Pakets schreibt (dieselbe Lehre wie beim Fenster der
/// Jira-Erweiterung, wo sie als <c>&lt;meta name="marke"&gt;</c> steht).
///
/// DAS KENNWORT WIRD NIRGENDS GESPEICHERT – weder in der settings.json noch in
/// der Registry. Die Datei liegt im Klartext neben der Exe und wird per
/// Netzfreigabe verteilt. Gemerkt wird nur der BENUTZERNAME, und auch das nur
/// als Bequemlichkeit.
///
/// FIRMENKONTO (IdP, seit 1.0.17): bietet der Server die Anmeldung ueber das
/// Firmenkonto an, steht der Knopf „Mit Firmenkonto anmelden" – er schliesst
/// die Maske mit <see cref="DialogResult.Yes"/>, die eigentliche Anmeldung
/// laeuft danach im Systembrowser (<c>IdpAnmeldung</c>). Die Kennwortfelder
/// sind dann der NOTWEG – mit PFLICHT-2FA (Betreiberentscheid 2026-12-01, loest
/// den vom 2026-11-27 ab, der sie ganz entfernt hatte): der Server nimmt das
/// Kennwort der AI-Maus mit IdP nur zusammen mit dem Einmal-Code an, auch von
/// Administratoren; Konten ohne 2FA weist er mit <c>idp_erforderlich</c> ab.
/// Bei <c>ad_modus = fallback</c> eingeklappt hinter einem Link, offen nach
/// einer gescheiterten IdP-Anmeldung (<c>kennwortOffen</c>), bei
/// <c>zusaetzlich</c> immer offen. Ohne IdP sieht die Maske aus wie vorher
/// (Kennwort, bei eingerichteter 2FA danach der Einmal-Code).
/// </summary>
internal sealed class LoginWindow : Form
{
    private readonly TextBox _benutzer = new() { Dock = DockStyle.Fill };
    private readonly TextBox _kennwort = new() { Dock = DockStyle.Fill, UseSystemPasswordChar = true };
    private readonly TextBox _totp = new() { Dock = DockStyle.Fill };
    private readonly Label _totpLabel;
    private readonly Label _benutzerLabel;
    private readonly Label _kennwortLabel;
    private readonly TableLayoutPanel _layout;
    private readonly Control _kopf;
    private readonly FlowLayoutPanel _knoepfe;
    private readonly Button _anmelden;
    private readonly LinkLabel? _zeigen;

    /// <summary>Wurde „Mit Firmenkonto anmelden" gewaehlt?</summary>
    public bool Firmenkonto => DialogResult == DialogResult.Yes;

    public string Benutzer => _benutzer.Text.Trim();

    public string Kennwort => _kennwort.Text;

    public string Totp => _totp.Text.Trim();

    public LoginWindow(AppSettings settings, bool totpNoetig = false, string benutzer = "",
                       IdpStatus? idp = null, bool kennwortOffen = false, string hinweis = "")
    {
        // Beim Nachfragen des Einmal-Codes gehoert die Maske der KENNWORT-
        // Anmeldung – dort gibt es keinen Firmenkonto-Knopf.
        bool mitIdp = idp is { Aktiv: true } && !totpNoetig;
        bool eingeklappt = mitIdp && idp!.KennwortEingeklappt && !kennwortOffen;
        Text = settings.Marke + " — " + Texte.AnmeldenTitel;
        // Dasselbe Symbol wie im Tray (TrayIconFactory.Fenster).
        Icon = TrayIconFactory.Fenster;
        ShowIcon = true;
        StartPosition = FormStartPosition.CenterScreen;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MinimizeBox = false;
        MaximizeBox = false;
        ShowInTaskbar = true;
        // ⚠ DPI-SKALIERUNG – gemeldet 2026-09-10: „bei Zoom groesser als 100%
        // werden Felder unvollstaendig und abgeschnitten angezeigt".
        //
        // Die Ursache ist eine Kette aus drei Teilen:
        //   1. `app.manifest` deklariert PerMonitorV2 – die Anwendung sagt
        //      Windows damit „ich skaliere selbst", und Windows streckt das
        //      Fenster NICHT mehr (kein Bitmap-Stretching als Notnagel).
        //   2. `AutoScaleMode.Font` braucht `AutoScaleDimensions` als
        //      Referenz. Die setzt sonst der Designer – diese Fenster sind
        //      aber von Hand gebaut, der Wert blieb (0,0), und der
        //      Skalierungsfaktor war damit 1.0. Es wurde also NICHT skaliert.
        //   3. Die Schrift skaliert trotzdem: `new Font("Segoe UI", 9f)` ist
        //      in PUNKT angegeben, und Punkt→Pixel haengt an der DPI.
        // Ergebnis: groessere Schrift in unveraenderten Kaesten – abgeschnitten.
        //
        // `Dpi` statt `Font`: der Faktor kommt dann direkt aus der DPI und
        // nicht aus einem Schriftvergleich, der bei fest gesetzter Punktgroesse
        // ohnehin immer 1.0 ergibt. 96 ist 100%.
        AutoScaleDimensions = new SizeF(96F, 96F);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Segoe UI", 9f);
        // Startwert; die tatsaechliche Hoehe rechnet `HoeheAnInhalt()` aus den
        // SICHTBAREN Zeilen (Firmenkonto-Knopf, Hinweis, Kennwortfelder je nach
        // Lage). Eine feste Zahl je Zeile hat im Projekt schon Bedienelemente
        // aus dem Fenster geschoben (Einstellungsdialog 2026-09-14).
        ClientSize = new Size(460, 160);

        var kopf = Marken.Kopf(settings);
        _kopf = kopf;

        var layout = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            ColumnCount = 2,
            Padding = new Padding(12, 4, 12, 4),
            // ⚠ DIESES FENSTER RECHNET SEINE HOEHE aus dem Inhalt (`ClientSize`
            //    oben, mit und ohne Einmal-Code). Der Rollbalken ist trotzdem
            //    Pflicht: er faengt auf, was die Rechnung nicht trifft – eine
            //    umbrechende Zeile bei grossem Zoom, eine kuenftig ergaenzte
            //    Zeile. Ohne ihn faellt sie WORTLOS aus dem Fenster, genau wie
            //    die Tastenkombination in den Einstellungen (2026-09-14).
            AutoScroll = true,
        };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 130));
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        _layout = layout;

        // ⚠ JEDE ZEILE MIT FESTER ZELLE (`AddRow`/`AddVoll`): die automatische
        // Platzierung des TableLayoutPanel ueberspringt UNSICHTBARE Controls,
        // und hier sind je nach Lage Hinweis, Knopf oder Kennwortfelder
        // unsichtbar – ab dort rutschte alles um eine Zelle (Einstellungsdialog,
        // gemeldet 2026-09-14 mit Screenshot).
        var hinweisLabel = new Label
        {
            Text = hinweis, AutoSize = true, MaximumSize = new Size(420, 0),
            ForeColor = Color.Firebrick, Margin = new Padding(0, 6, 0, 6),
            Visible = hinweis.Length > 0,
        };
        AddVoll(layout, hinweisLabel);

        Button? idpKnopf = null;
        if (mitIdp)
        {
            // ⚠ HAUSFARBE + GROESSE EINES REGULAEREN KNOPFS (gemeldet 2026-12-15:
            // „SSO-Knopf nicht deutlich genug zu erkennen"). Der Systemknopf war
            // grau wie jedes andere Bedienelement – die Hauptaktion der Maske
            // ging darin unter. Jetzt flach in der Akzentfarbe, Hoehe wie
            // Anmelden/Abbrechen (28), Breite aus dem Text, mindestens 110.
            var akzent = Marken.AkzentFarbe(settings.Akzent);
            if (akzent == SystemColors.ControlText) { akzent = SystemColors.Highlight; }
            idpKnopf = new Button
            {
                Text = Texte.IdpKnopf, AutoSize = true,
                AutoSizeMode = AutoSizeMode.GrowAndShrink,
                MinimumSize = new Size(110, 28),
                Padding = new Padding(14, 0, 14, 0),
                Margin = new Padding(0, 4, 0, 4),
                Anchor = AnchorStyles.Left,
                FlatStyle = FlatStyle.Flat,
                BackColor = akzent,
                ForeColor = Marken.SchriftAuf(akzent),
                Font = new Font("Segoe UI", 9f, FontStyle.Bold),
                Cursor = Cursors.Hand,
                UseVisualStyleBackColor = false,
                DialogResult = DialogResult.Yes,
            };
            idpKnopf.FlatAppearance.BorderSize = 0;
            idpKnopf.FlatAppearance.MouseOverBackColor = ControlPaint.Dark(akzent, 0.08f);
            idpKnopf.FlatAppearance.MouseDownBackColor = ControlPaint.Dark(akzent, 0.18f);
            AddVoll(layout, idpKnopf);
            _zeigen = new LinkLabel
            {
                Text = Texte.IdpKennwortZeigen, AutoSize = true,
                Margin = new Padding(0, 8, 0, 4), Visible = eingeklappt,
            };
            AddVoll(layout, _zeigen);
        }

        _benutzerLabel = AddRow(layout, Texte.Benutzername, _benutzer);
        _kennwortLabel = AddRow(layout, Texte.Kennwort, _kennwort);
        _totpLabel = AddRow(layout, Texte.EinmalCode, _totp);
        _totpLabel.Visible = totpNoetig;
        _totp.Visible = totpNoetig;

        var anmelden = new Button
        {
            Text = "&" + Texte.Anmelden, Width = 110, Height = 28,
            DialogResult = DialogResult.OK,
        };
        _anmelden = anmelden;
        var abbrechen = new Button
        {
            Text = Texte.Abbrechen, Width = 110, Height = 28,
            DialogResult = DialogResult.Cancel,
        };

        var knoepfe = new FlowLayoutPanel
        {
            Dock = DockStyle.Bottom,
            FlowDirection = FlowDirection.RightToLeft,
            Height = 46,
            Padding = new Padding(12, 8, 12, 8),
        };
        knoepfe.Controls.Add(abbrechen);
        knoepfe.Controls.Add(anmelden);
        _knoepfe = knoepfe;

        Controls.Add(layout);
        Controls.Add(knoepfe);
        Controls.Add(kopf);

        AcceptButton = anmelden;
        CancelButton = abbrechen;

        // Eingeklappt: Kennwortzeilen und Anmelden-Knopf verborgen, Enter
        // startet die Firmenkonto-Anmeldung. Der Link klappt auf.
        if (eingeklappt)
        {
            KennwortZeigen(false);
            AcceptButton = idpKnopf;
        }
        if (_zeigen is not null)
        {
            _zeigen.LinkClicked += (_, _) =>
            {
                KennwortZeigen(true);
                _zeigen.Visible = false;
                AcceptButton = anmelden;
                HoeheAnInhalt();
                (_benutzer.Text.Length > 0 ? _kennwort : _benutzer).Focus();
            };
        }
        HoeheAnInhalt();

        // ⚠ DIE PRUEFUNG SITZT IM SCHLIESSEN, nicht am Knopf: `DialogResult.OK`
        // am Button schliesst das Fenster, BEVOR ein Click-Handler laufen
        // koennte. Ohne diesen Zweig ginge eine leere oder unbrauchbare Adresse
        // durch und die Anmeldung scheiterte danach mit einer Meldung, aus der
        // niemand ableiten kann, dass die ADRESSE das Problem ist.
        FormClosing += (_, e) =>
        {
            if (DialogResult != DialogResult.OK) { return; }
            if (Benutzer.Length == 0)
            {
                e.Cancel = true;
                ActiveControl = _benutzer;
            }
        };

        // Vorbelegen und den Fokus auf das erste LEERE Feld setzen: bei
        // bekanntem Benutzer ist das Kennwort gemeint, beim Nachfragen des
        // Einmal-Codes dieser.
        _benutzer.Text = benutzer.Length > 0 ? benutzer : settings.Benutzer;
        Control eingabe = totpNoetig ? _totp
                        : _benutzer.Text.Length > 0 ? _kennwort
                        : _benutzer;
        if (eingeklappt && idpKnopf is not null)
        {
            eingabe = idpKnopf;
        }
        ActiveControl = eingabe;

        // ⚠ BEIM START STEHT DIE MASKE SONST HINTER ALLEM (Vorgabe 2026-11-11:
        // „Fokus auf dem Eingabefeld"). Die Anwendung hat dann kein sichtbares
        // Fenster im Vordergrund – Windows laesst ein neues Fenster eines
        // Hintergrundprozesses nur in der Taskleiste blinken, und die
        // Tastatur bleibt beim vorigen Programm. `ActiveControl` allein setzt
        // den Fokus nur INNERHALB des Fensters. Deshalb nach dem Anzeigen:
        // kurz TopMost (holt es sichtbar nach vorn), aktivieren, in den
        // Vordergrund bitten und den Fokus ausdruecklich ins Feld setzen.
        Shown += (_, _) =>
        {
            TopMost = true;
            Activate();
            NativeMethods.SetForegroundWindow(Handle);
            TopMost = false;
            eingabe.Focus();
        };
    }


    /// <summary>Kennwortzeilen und Anmelden-Knopf ein- oder ausblenden.</summary>
    private void KennwortZeigen(bool an)
    {
        _benutzerLabel.Visible = an;
        _benutzer.Visible = an;
        _kennwortLabel.Visible = an;
        _kennwort.Visible = an;
        _anmelden.Visible = an;
    }

    /// <summary>Hoehe aus dem SICHTBAREN Inhalt rechnen, gedeckelt auf den
    /// Bildschirm. Bauart wie <c>SettingsWindow.HoeheAnInhaltBinden</c>.
    ///
    /// ⚠ FAIL-SAFE: scheitert die Rechnung, bleibt die bisherige Hoehe stehen,
    /// und `AutoScroll` traegt den Rest – ein Wurf hier duerfte NIE die
    /// Anmeldung verhindern.</summary>
    private void HoeheAnInhalt()
    {
        try
        {
            int zeilen = _layout.GetPreferredSize(new Size(ClientSize.Width, 0)).Height;
            int rand = Math.Max(_kopf.Height, _kopf.PreferredSize.Height) + _knoepfe.Height;
            // Titelleiste und Rahmen zaehlen nicht zu `ClientSize`.
            int platz = Screen.FromPoint(Cursor.Position).WorkingArea.Height - 80;
            ClientSize = new Size(ClientSize.Width,
                                  Math.Clamp(zeilen + rand, 140, Math.Max(140, platz)));
        }
        catch
        {
            // Startgroesse bleibt, AutoScroll faengt auf.
        }
    }

    /// <summary>Zeile mit Beschriftung links und Feld rechts – in FESTER Zelle.</summary>
    private static Label AddRow(TableLayoutPanel layout, string caption, Control editor)
    {
        var label = new Label
        {
            Text = caption,
            Dock = DockStyle.Fill,
            TextAlign = ContentAlignment.MiddleLeft,
            Margin = new Padding(0, 0, 8, 0),
        };

        int zeile = layout.RowStyles.Count;
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowCount = zeile + 1;
        layout.Controls.Add(label, 0, zeile);
        layout.Controls.Add(editor, 1, zeile);
        editor.Margin = new Padding(0, 3, 0, 6);
        return label;
    }

    /// <summary>Zeile ueber beide Spalten – in FESTER Zelle.</summary>
    private static void AddVoll(TableLayoutPanel layout, Control c)
    {
        int zeile = layout.RowStyles.Count;
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowCount = zeile + 1;
        layout.Controls.Add(c, 0, zeile);
        layout.SetColumnSpan(c, 2);
    }
}
