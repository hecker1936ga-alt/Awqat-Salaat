import io,os,re
def sub(f,old,new,count=1):
    s=io.open(f,encoding='utf-8',newline='').read()
    nl='\r\n' if '\r\n' in s else '\n'
    old,new=old.replace('\n',nl),new.replace('\n',nl)
    assert s.count(old)>=1,(f,old)
    s=s.replace(old,new,count)
    io.open(f,'w',encoding='utf-8',newline='').write(s)
C='AwqatSalaat.Common/'
sub(C+'Data/PrayerTimesService.cs','CSV = 4,','CSV = 4,\n        JAKIM = 5,')
os.makedirs(C+'Services/JAKIM',exist_ok=True)
def new(n,t):
    io.open(C+'Services/JAKIM/'+n,'w',encoding='utf-8-sig',newline='\r\n').write(t)
new('JakimRequest.cs','''using System.Globalization;

namespace AwqatSalaat.Services.JAKIM
{
    public class JakimRequest : WebRequestBase
    {
        // Empty means "detect the zone from the coordinates"
        public string Zone { get; set; }

        public override string GetUrl()
        {
            var path = string.IsNullOrEmpty(Zone)
                ? $"gps/{Latitude.ToString(CultureInfo.InvariantCulture)}/{Longitude.ToString(CultureInfo.InvariantCulture)}"
                : Zone;

            return $"https://api.waktusolat.app/v2/solat/{path}?year={Date.Year}&month={Date.Month}";
        }
    }
}
''')
new('JakimZones.cs','''using Newtonsoft.Json;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

namespace AwqatSalaat.Services.JAKIM
{
    public class JakimZone
    {
        [JsonProperty("jakimCode")]
        public string Code { get; set; }
        [JsonProperty("negeri")]
        public string State { get; set; }
        [JsonProperty("daerah")]
        public string District { get; set; }

        public string DisplayName => string.IsNullOrEmpty(Code)
            ? "Auto (from coordinates)"
            : $"{Code} - {State}: {District}";
    }

    // Zones are fetched from the API instead of being hardcoded because they can change
    // (e.g. Selangor moves to district-based zones in 2027)
    public static class JakimZones
    {
        private static List<JakimZone> zones;

        public static async Task<IReadOnlyList<JakimZone>> GetAsync()
        {
            if (zones is null)
            {
                var list = await JakimClient.GetJsonAsync<List<JakimZone>>("https://api.waktusolat.app/zones");
                list = list.OrderBy(z => z.Code).ToList();
                list.Insert(0, new JakimZone { Code = "" });
                zones = list;
            }

            return zones;
        }
    }
}
''')
new('JakimClient.cs','''using AwqatSalaat.Data;
using Newtonsoft.Json;
using Serilog;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Net.Http;
using System.Threading.Tasks;

namespace AwqatSalaat.Services.JAKIM
{
    public class JakimClient : IServiceClient
    {
        public bool SupportMonthlyData => true;

        // Use a static HttpClient to avoid port-exhaustion problem
        private static readonly HttpClient _httpClient = new HttpClient();
        private static readonly TimeSpan MalaysiaOffset = TimeSpan.FromHours(8);

        static JakimClient()
        {
            _httpClient.DefaultRequestHeaders.Add("User-Agent", "Awqat Salaat");
        }

        public async Task<ServiceData> GetDataAsync(IRequest request)
        {
            var req = (JakimRequest)request;
            Log.Debug("[JAKIM] Getting data for request: {@request}", req);

            var res = await GetJsonAsync<MonthResponse>(req.GetUrl());

            if (res.Prayers is null || res.Prayers.Count == 0)
            {
                throw new Exception("JAKIM service did not respond with data.");
            }

            var times = res.Prayers.ToDictionary(
                d => new DateTime(res.Year, res.Month, d.Day),
                d => new PrayerTimes(new Dictionary<string, DateTime>
                {
                    [nameof(PrayerTimes.Fajr)] = ToMalaysiaTime(d.Fajr),
                    [nameof(PrayerTimes.Shuruq)] = ToMalaysiaTime(d.Syuruk),
                    [nameof(PrayerTimes.Dhuhr)] = ToMalaysiaTime(d.Dhuhr),
                    [nameof(PrayerTimes.Asr)] = ToMalaysiaTime(d.Asr),
                    [nameof(PrayerTimes.Maghrib)] = ToMalaysiaTime(d.Maghrib),
                    [nameof(PrayerTimes.Isha)] = ToMalaysiaTime(d.Isha),
                }));

            string district = res.Zone;

            try
            {
                var zone = (await JakimZones.GetAsync()).FirstOrDefault(z => z.Code == res.Zone);

                if (zone != null)
                {
                    district = $"{zone.District} ({zone.Code})";
                }
            }
            catch (Exception ex)
            {
                // The zone name is only cosmetic, so don't lose the times because of it
                Log.Warning(ex, "[JAKIM] Could not get the zones list");
            }

            return new ServiceData
            {
                Times = times,
                Location = new Location { Country = "Malaysia", City = district },
            };
        }

        internal static async Task<T> GetJsonAsync<T>(string url)
        {
            try
            {
                Log.Debug($"[JAKIM] Getting data from: {url}");

                using (var response = await _httpClient.GetAsync(url))
                {
                    var body = await response.Content.ReadAsStringAsync();

                    if (!response.IsSuccessStatusCode)
                    {
                        throw new Exception($"JAKIM service error (StatusCode={response.StatusCode}): {body}");
                    }

                    return JsonConvert.DeserializeObject<T>(body);
                }
            }
            catch (HttpRequestException hre)
            {
                throw new NetworkException("Could not reach the server.", hre);
            }
            catch (TaskCanceledException tce)
            {
                throw new NetworkException("The server took too long to respond.", tce);
            }
        }

        private static DateTime ToMalaysiaTime(long unixSeconds)
            => DateTime.SpecifyKind(DateTimeOffset.FromUnixTimeSeconds(unixSeconds).ToOffset(MalaysiaOffset).DateTime, DateTimeKind.Unspecified);

        private class MonthResponse
        {
            [JsonProperty("zone")]
            public string Zone { get; set; }
            [JsonProperty("year")]
            public int Year { get; set; }
            [JsonProperty("month_number")]
            public int Month { get; set; }
            [JsonProperty("prayers")]
            public List<Day_> Prayers { get; set; }
        }

        private class Day_
        {
            [JsonProperty("day")]
            public int Day { get; set; }
            public long Fajr { get; set; }
            public long Syuruk { get; set; }
            public long Dhuhr { get; set; }
            public long Asr { get; set; }
            public long Maghrib { get; set; }
            public long Isha { get; set; }
        }
    }
}
''')
for f in ['ViewModels/WidgetViewModel.cs','ViewModels/CalendarViewModel.cs']:
    sub(C+f,'using AwqatSalaat.Services.CSV;','using AwqatSalaat.Services.CSV;\nusing AwqatSalaat.Services.JAKIM;')
w=C+'ViewModels/WidgetViewModel.cs'
sub(w,'                case PrayerTimesService.CSV:\n                    serviceClient','                case PrayerTimesService.JAKIM:\n                    serviceClient = new JakimClient();\n                    break;\n                case PrayerTimesService.CSV:\n                    serviceClient')
sub(w,'                case PrayerTimesService.CSV:\n                    request =','                case PrayerTimesService.JAKIM:\n                    request = new JakimRequest { Zone = settings.JakimZone };\n                    break;\n                case PrayerTimesService.CSV:\n                    request =')
c=C+'ViewModels/CalendarViewModel.cs'
sub(c,'                case PrayerTimesService.CSV:\n                    return','                case PrayerTimesService.JAKIM:\n                    return new JakimClient();\n                case PrayerTimesService.CSV:\n                    return')
sub(c,'                case PrayerTimesService.CSV:\n                    request =','                case PrayerTimesService.JAKIM:\n                    request = new JakimRequest { Zone = Settings.JakimZone };\n                    break;\n                case PrayerTimesService.CSV:\n                    request =')
for f in [w,c]:
    sub(f,'Service == PrayerTimesService.QCH)\n            {\n                country','Service == PrayerTimesService.QCH || '+('WidgetSettings.' if f==w else '')+'Settings.Service == PrayerTimesService.JAKIM)\n            {\n                country')
s=C+'ViewModels/WidgetSettingsViewModel.cs'
sub(s,'                case PrayerTimesService.CSV:\n','                case PrayerTimesService.JAKIM:\n                    if (string.IsNullOrEmpty(Realtime.JakimZone) && locationMode == LocationDetectionMode.ByCountryCode)\n                    {\n                        error = ServiceValdiationError.MissingCoordinates;\n                    }\n                    break;\n                case PrayerTimesService.CSV:\n')
for p in ['Realtime','Settings']:
    sub(s,p+'.QchCity,\n',p+'.QchCity,\n                    '+p+'.JakimZone,\n')
sub(C+'Properties/Settings.settings','    <Setting Name="CSV_FilePath"','    <Setting Name="JakimZone" Type="System.String" Scope="User">\n      <Value Profile="(Default)" />\n    </Setting>\n    <Setting Name="CSV_FilePath"')
d=C+'Properties/Settings.Designer.cs'
m='        [global::System.Configuration.UserScopedSettingAttribute()]\n        [global::System.Diagnostics.DebuggerNonUserCodeAttribute()]\n        [global::System.Configuration.DefaultSettingValueAttribute("")]\n        public string CSV_FilePath'
sub(d,m,m.replace('CSV_FilePath','JakimZone')+' {\n            get {\n                return ((string)(this["JakimZone"]));\n            }\n            set {\n                this["JakimZone"] = value;\n            }\n        }\n        \n'+m)
sub(C+'Properties/Resources.resx','</root>','''  <data name="Data.PrayerTimesService.JAKIM" xml:space="preserve">
    <value>JAKIM (Malaysia)</value>
  </data>
  <data name="UI.Settings.JakimZone" xml:space="preserve">
    <value>Prayer zone</value>
  </data>
  <data name="UI.Settings.JakimZoneDescription" xml:space="preserve">
    <value>Pick your JAKIM zone, or Auto to detect it from the coordinates in Location settings. Calculation method and juristic school do not apply.</value>
  </data>
</root>''')
# UI
x='AwqatSalaat/UI/Views/SettingsPanel.xaml'
sub(x,'<controls:SettingsItem x:Name="qchCitySetting"','<controls:SettingsItem x:Name="jakimZoneSetting" Header="{mk:I18n UI.Settings.JakimZone}" Description="{mk:I18n UI.Settings.JakimZoneDescription}">\n                            <ComboBox x:Name="jakimZoneCombo" SelectedValue="{Binding Realtime.JakimZone}" SelectedValuePath="Code" DisplayMemberPath="DisplayName" HorizontalAlignment="Left" MinWidth="300" MaxWidth="450" FlowDirection="LeftToRight"/>\n                        </controls:SettingsItem>\n                        <controls:SettingsItem x:Name="qchCitySetting"')
x='AwqatSalaat.WinUI/Views/SettingsPanel.xaml'
sub(x,'<ctrl:SettingsItem x:Name="qchCitySetting"','<ctrl:SettingsItem x:Name="jakimZoneSetting" Header="{mk:I18n Key=UI.Settings.JakimZone}" Description="{mk:I18n Key=UI.Settings.JakimZoneDescription}">\n                                <ComboBox x:Name="jakimZoneCombo" SelectedValue="{Binding Realtime.JakimZone, Mode=TwoWay}" SelectedValuePath="Code" DisplayMemberPath="DisplayName" HorizontalAlignment="Left" MinWidth="300" MaxWidth="450" FlowDirection="LeftToRight"/>\n                            </ctrl:SettingsItem>\n                            <ctrl:SettingsItem x:Name="qchCitySetting"')
for f,setter in [('AwqatSalaat/UI/Views/SettingsPanel.xaml.cs','jakimZoneCombo.SetCurrentValue(System.Windows.Controls.Primitives.Selector.SelectedValueProperty, ViewModel.Realtime.JakimZone);'),('AwqatSalaat.WinUI/Views/SettingsPanel.xaml.cs','jakimZoneCombo.SelectedValue = ViewModel.Realtime.JakimZone;')]:
    sub(f,'            qchCitySetting.Visibility =','''            bool isJakim = ViewModel.Realtime.Service == Data.PrayerTimesService.JAKIM;
            jakimZoneSetting.Visibility = isJakim ? Visibility.Visible : Visibility.Collapsed;

            if (isJakim)
            {
                LoadJakimZones();
            }

            qchCitySetting.Visibility =''')
    sub(f,'        private void OnServiceChanged()','''        private async void LoadJakimZones()
        {
            if (jakimZoneCombo.ItemsSource != null)
            {
                return;
            }

            try
            {
                var zones = await Services.JAKIM.JakimZones.GetAsync();
                jakimZoneCombo.ItemsSource = zones;
                '''+setter+'''
            }
            catch (System.Exception ex)
            {
                // It will be retried the next time the service settings are shown
                Log.Error(ex, "Could not load JAKIM zones");
            }
        }

        private void OnServiceChanged()''')

# --- Raise the 30 min / 720 min caps to 1440 (24 h) ---
import glob, re
def edit(f, pattern, repl):
    s = io.open(f, encoding='utf-8', newline='').read()
    s, n = re.subn(pattern, repl, s)
    assert n, (f, pattern)
    io.open(f, 'w', encoding='utf-8', newline='').write(s)

# Elapsed time was stored as a byte (max 255), so widen it
edit(C+'Properties/Settings.settings', r'System\.Byte', 'System.UInt16')
edit(C+'Properties/Settings.Designer.cs', r'public byte (\w*Elapsed\w*)', r'public ushort \1')
edit(C+'Properties/Settings.Designer.cs', r'\(\(byte\)\(this\["(\w*Elapsed\w*)"\]\)\)', r'((ushort)(this["\1"]))')
edit(C+'Configurations/PrayerConfig.cs', r'\bbyte\b', 'ushort')
edit(C+'Extensions/PrayerConfigExtensions.cs', r'byte EffectiveElapsedTime', 'ushort EffectiveElapsedTime')
edit(C+'ViewModels/PrayerTimeViewModel.cs', r'public byte DistanceElapsed', 'public ushort DistanceElapsed')
for f in ['AwqatSalaat.WinUI/Views/SettingsPanel.xaml', 'AwqatSalaat/UI/Views/SettingsPanel.xaml']:
    edit(f, r'Maximum="(30|720)"', 'Maximum="1440"')

# --- Notifications: fall back to the simpler registration if the first one fails ---
edit('AwqatSalaat.WinUI/Notification/NotificationManager.cs',
     r'AppNotificationManager\.Default\.Register\(LocaleManager\.Default\.Get\("Data\.AppName"\), new Uri\(iconPath\)\);',
     'try { AppNotificationManager.Default.Register(LocaleManager.Default.Get("Data.AppName"), new Uri(iconPath)); }\n'
     '            catch (Exception ex) { Log.Warning(ex, "Register with name and icon failed"); AppNotificationManager.Default.Register(); }')

# --- "Test notification" button (Windows 11 version) ---
edit('AwqatSalaat.WinUI/Notification/NotificationManager.cs',
     r'(?m)^(        private static void OnNotificationInvoked)',
     '        public static bool SendTestToast()\n'
     '        {\n'
     '            if (!m_isRegistered) Init();\n\n'
     '            var notification = new AppNotificationBuilder()\n'
     '                .SetTag("test")\n'
     '                .AddText(LocaleManager.Default.Get("Data.AppName"))\n'
     '                .AddText("Test notification. Notifications are working.")\n'
     '                .BuildNotification();\n\n'
     '            AppNotificationManager.Default.Show(notification);\n'
     '            Log.Information($"Test notification ID: {notification.Id}");\n\n'
     '            return notification.Id != 0;\n'
     '        }\n\n'
     r'\1')
sub('AwqatSalaat.WinUI/Views/SettingsPanel.xaml',
    '<ctrl:SettingsItem Header="{mk:I18n Key=UI.Settings.ElapsedPeriod}"',
    '<ctrl:SettingsItem Header="Test notification" Description="Send a sample Windows notification">\n'
    '                                <Button Content="Send test" Click="TestNotification_Click" HorizontalAlignment="Left"/>\n'
    '                            </ctrl:SettingsItem>\n'
    '                            <ctrl:SettingsItem Header="{mk:I18n Key=UI.Settings.ElapsedPeriod}"')
sub('AwqatSalaat.WinUI/Views/SettingsPanel.xaml.cs',
    '        private void OnServiceChanged()',
    '''        private void TestNotification_Click(object sender, RoutedEventArgs e)
        {
            try
            {
                if (!Notification.NotificationManager.SendTestToast())
                {
                    Helpers.MessageBox.Warning("Windows did not accept the notification.");
                }
            }
            catch (Exception ex)
            {
                Log.Warning(ex, "Test notification failed");
                Helpers.MessageBox.Warning("Notification test failed: " + ex.Message);
            }
        }

        private void OnServiceChanged()''')

# --- Long "after prayer" times can leave several prayers "recently entered" at once: show the latest ---
sub(C+'ViewModels/WidgetViewModel.cs',
    'Items.SingleOrDefault(i => i.State == PrayerTimeState.EnteredRecently)',
    'Items.Where(i => i.State == PrayerTimeState.EnteredRecently).OrderByDescending(i => i.Time).FirstOrDefault()')
