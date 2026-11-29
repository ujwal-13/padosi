import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:padosi_app/core/format.dart';
import 'package:padosi_app/shared/widgets/thinking_orb.dart';

void main() {
  test('Indian number formatting', () {
    expect(rs(123456), '₹1,23,456');
    expect(rs(420), '₹420');
  });

  testWidgets('ThinkingPanel shows the stage text', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: ThinkingPanel(stage: 'Finding nearby shops…'))));
    expect(find.text('Finding nearby shops…'), findsOneWidget);
  });
}
