import 'package:intl/intl.dart';

final _inr = NumberFormat.decimalPattern('en_IN');

/// ₹1,23,456 style (Indian grouping, no paise).
String rs(num v) => '₹${_inr.format(v.round())}';

/// 1,23,456 style.
String n(num v) => _inr.format(v);

String plural(int k, String one, String many) => k == 1 ? one : many;

String passHolders(int k) =>
    '${n(k)} ${plural(k, 'pass holder', 'pass holders')}';

const _days = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const _months = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];

/// 7:30 PM
String timeLabel(DateTime d) {
  final h = d.hour % 12 == 0 ? 12 : d.hour % 12;
  final ap = d.hour >= 12 ? 'PM' : 'AM';
  return '$h:${d.minute.toString().padLeft(2, '0')} $ap';
}

/// Sun 29 Nov
String dayLabel(DateTime d) =>
    '${_days[d.weekday - 1]} ${d.day} ${_months[d.month - 1]}';

/// 3 PM, 3:30 PM, 11 PM (hours as doubles, 22.5 = 10:30 PM)
String hourLabel(double h) {
  final hh = h.floor() % 24;
  final mm = ((h - h.floor()) * 60).round();
  final ap = hh >= 12 ? 'PM' : 'AM';
  final x = hh % 12 == 0 ? 12 : hh % 12;
  return mm == 0 ? '$x $ap' : '$x:${mm.toString().padLeft(2, '0')} $ap';
}

String windowsLabel(List<(double, double)> w) =>
    w.map((e) => '${hourLabel(e.$1)} – ${hourLabel(e.$2)}').join(', ');

/// "1 min walk", "4 min walk", "Next door"
String walkLabel(double walkMin) {
  if (walkMin < 0.75) return 'Next door';
  return '${walkMin.round()} min walk';
}

String distanceLabel(double m) =>
    m < 1000 ? '${m.round()} m' : '${(m / 1000).toStringAsFixed(1)} km';

/// 14:05 countdown text.
String countdown(Duration d) {
  if (d.isNegative) return '0:00';
  final m = d.inMinutes;
  final s = d.inSeconds % 60;
  return '$m:${s.toString().padLeft(2, '0')}';
}
