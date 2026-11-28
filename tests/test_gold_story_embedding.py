from twits_mcp.gold_story_embedding_relevance import classify


def report(text, time='2025-10-22T12:00:00Z'):
    return dict(text=text, publication_time=time)


def test_preserves_cancelled_meeting_link_and_rejects_other_putin_headlines():
    anchor = report('Russia strikes Ukraine after Trump–Putin meeting cancelled')
    earlier = report('Trump: no plans to meet Putin now, says talks on Ukraine would be wasted',
                     '2025-10-22T02:20:00Z')
    other = report('Trump and Putin still planning a meeting in Budapest')
    assert classify(anchor, earlier) == ('related', 'trump_putin_meeting_cancelled')
    assert classify(anchor, other) is None


def test_known_development_checks_numbers_and_negotiation_status():
    anchor = report('Trump: China may face 155% tariffs on Nov 1 if no deal')
    assert classify(anchor, report('November 1st tariffs on China will be about 155%'))
    assert classify(anchor, report('China may face 100% tariffs on November 1')) is None
    assert classify(anchor, report('China may face 155% tariffs on November 15')) is None

    consensus = report('US and China reach trade consensus after talks')
    earlier = report('China reached a preliminary trade agreement with the US')
    discussing = report('US and China are still discussing a possible trade agreement')
    assert classify(consensus, earlier)[0] == 'related'
    assert classify(consensus, discussing)[0] == 'background'


def test_earlier_tariff_rates_need_the_same_action_and_deadline():
    anchor = report('Trump: China may pay 155% tariff if no deal by Nov 1')
    earlier = '2025-10-10T20:51:45Z'
    assert classify(anchor, report('Trump: US will impose 100% tariff on China starting Nov 1', earlier)) == (
        'related', 'earlier_rate_same_tariff_deadline')
    for different in (
        'Trump: US will impose 100% tariff on China starting Nov 15',
        'China will impose 100% tariffs on the US starting Nov 1',
        'Canada will impose 100% tariffs on China starting Nov 1',
    ):
        assert classify(anchor, report(different, earlier)) is None


def test_different_cpi_release_periods_are_rejected():
    january = report('US January core CPI (MOM) actual 0.2%')
    december = report('US December core CPI (MOM) actual 0.2%')
    assert classify(january, december) is None


def test_ppi_links_components_of_same_release():
    anchor = report('US Feb. producer prices rise 0.7% M/M; est. +0.3%', '2026-03-18T12:30:11Z')
    earlier = '2026-03-18T12:30:10Z'
    assert classify(anchor, report('US Feb. producer prices rise 3.4% Y/Y; est. +3.0%', earlier)) == (
        'related', 'same_us_ppi_release')
    assert classify(anchor, report('US Jan. producer prices rise 3.4% Y/Y', earlier)) is None
    assert classify(anchor, report('Japan Feb. producer prices rise 3.4% Y/Y', earlier)) is None


def test_recurring_launch_alert_needs_a_close_reporting_window():
    anchor = report('Detection of missile launches from Iran towards northern Israel', '2026-03-24T02:07:49Z')
    text = 'Israeli army: detection of missile launches from Iran towards Israel'
    assert classify(anchor, report(text, '2026-03-22T13:40:43Z')) is None
    assert classify(anchor, report(text, '2026-03-24T02:06:43Z')) == ('related', 'strong_wording_overlap')
