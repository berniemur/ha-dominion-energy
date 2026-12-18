<img src="https://raw.githubusercontent.com/berniemur/ha-dominion-energy/main/custom_components/dominion_energy/brand/icon.png" alt="Dominion Energy (Unofficial) icon" width="96" align="right">

# Dominion Energy (Unofficial) for Home Assistant

Brings your **Dominion Energy Virginia / North Carolina** electricity usage and bill information into Home Assistant, including the **Energy dashboard**.

> **Unofficial.** This project is not made, endorsed or supported by Dominion Energy. It talks to the same service the Dominion website and app use, through the open-source [`dompower`](https://pypi.org/project/dompower/) library. Dominion can change that service at any time, which may break this integration until it is updated.

## What you get

- **Hourly electricity use** for the Energy dashboard, from your smart meter's 30-minute readings. The first setup loads the last 90 days.
- **Cost that matches your bill.** Each hour of your most recent billing period is priced so the period adds up exactly to the amount Dominion billed. Hours since then are estimated at the same rate and corrected when the next bill arrives.
- **Bill sensors:** last bill amount (with its billing period), last bill usage, usage so far this billing period, effective rate ($/kWh), billing period end date, rate plan, and the time of the latest usage data.
- **Off-Peak Plan sensors** (only for accounts on Dominion's time-of-use [Off-Peak Plan](https://www.dominionenergy.com/virginia/rates-and-tariffs/off-peak-plan)): see below.

## Screenshots

<table>
  <tr>
    <td align="center" width="50%">
      <img src="https://raw.githubusercontent.com/berniemur/ha-dominion-energy/main/docs/images/energy-dashboard.jpg" alt="Home Assistant Energy dashboard showing a week of Dominion Energy usage and cost" width="320"><br>
      <sub><b>Energy dashboard:</b> daily usage and bill-matched cost</sub>
    </td>
    <td align="center" width="50%">
      <img src="https://raw.githubusercontent.com/berniemur/ha-dominion-energy/main/docs/images/dashboard-sensors.jpg" alt="Dashboard cards showing yesterday's and this month's usage, last bill, billing period usage, rate, rate plan and a 30-day usage chart" width="320"><br>
      <sub><b>Bill sensors on a dashboard:</b> last bill, billing period, rate and daily use</sub>
    </td>
  </tr>
</table>

## Requirements

- A Dominion Energy **Virginia or North Carolina** residential account with a **smart meter**, enrolled in Detailed Energy Usage on dominionenergy.com. South Carolina accounts are not supported.
- Home Assistant **2026.3** or newer.
- Your Dominion username and password, and access to the phone or email Dominion sends sign-in codes to.

## Installation

### Marketplace (recommended)

1. In Home Assistant, go to **Settings → Marketplace**.
2. Select **Add from link** (top right), enter `berniemur/ha-dominion-energy` and select **Add**.
3. Open **Dominion Energy (Unofficial)**, install it, then restart Home Assistant.

### Manual

Copy `custom_components/dominion_energy` from this repository into the `custom_components` folder of your Home Assistant configuration, then restart Home Assistant.

## Setup

1. Go to **Settings → Devices & services → Add integration** and search for **Dominion Energy (Unofficial)**.
2. Enter your Dominion email or username and password. Your password is used only to sign in and is **not saved**; Home Assistant keeps the sign-in tokens Dominion returns and renews them automatically.
3. Choose where Dominion should send the verification code, then enter it within about 5 minutes.
4. If you have more than one account, choose one. Add the integration again for each extra account.

### Add it to the Energy dashboard

Go to **Settings → Dashboards → Energy**, then under **Electricity grid** select **Add consumption**:

- **Consumed energy:** `Dominion Energy <account> consumption`
- **Cost:** choose **Use an entity tracking the total costs** and pick `Dominion Energy <account> cost`

The history can take up to two hours to appear in the Energy dashboard after the first import.

## Sensors

| Sensor | What it shows |
|---|---|
| Last bill amount | Total of your last bill. Attributes: `bill_period_start`, `bill_period_end` |
| Last bill usage | kWh on your last bill |
| Current billing period usage | kWh so far in the current billing period |
| Effective rate | Last bill's total divided by its kWh, all charges included |
| Current billing period ends | End date of the current billing period |
| Rate plan | `Standard` or `Time-of-use` |
| Latest usage data | The latest hour Dominion has reported (diagnostic) |

## Off-Peak Plan (time-of-use)

If your account is on Dominion's Off-Peak Plan, the integration also creates:

| Entity | What it shows |
|---|---|
| Price period (sensor) | `On-peak`, `Off-peak` or `Super off-peak` right now. Attributes: `season`, `period_key` |
| Current price (sensor) | Price per kWh right now, from the plan's price table |
| Next price change (sensor) | When the price next changes. Attributes: `next_period`, `next_price` |
| On-peak (binary sensor) | On during on-peak hours, handy for automations (for example, delay the dryer or pre-cool the house) |

These change on the hour from the published schedule, so they work even while Dominion's usage data is a day behind. On this plan, cost in the Energy dashboard is also weighted by period, so on-peak hours cost more, and each billing period still adds up to the bill.

**Schedule** (Eastern time):

| | Summer (May–September) | Winter (October–April) |
|---|---|---|
| Super off-peak | Every day 12 AM–5 AM | Every day 12 AM–5 AM |
| On-peak (weekdays) | 3 PM–6 PM | 6 AM–9 AM and 5 PM–8 PM |
| Off-peak | All other hours | All other hours |

Weekends and six holidays (New Year's Day, Memorial Day, Independence Day, Labor Day, Thanksgiving Day and Christmas Day) have no on-peak hours. Holidays are applied on their actual date.

**Prices.** The integration ships with Dominion's posted prices, but Dominion changes them from time to time. To update them, go to **Settings → Devices & services → Dominion Energy (Unofficial) → Configure** and enter the prices from Dominion's [Off-Peak Plan page](https://www.dominionenergy.com/virginia/rates-and-tariffs/off-peak-plan). The posted prices may not include every rider and tax on your bill; the Energy dashboard cost is scaled to your actual bill either way.

## Good to know

- **Data is about a day behind.** Dominion publishes smart-meter data roughly a day later, so "today" fills in tomorrow. The integration checks every 6 hours and re-reads the last 3 days each time.
- **Signing in again.** Dominion's sign-in has to be renewed every 30 minutes, which the integration does in the background. If Home Assistant is off for longer than that, Home Assistant will ask you to sign in again (Settings → Devices & services). Your history is kept.
- **Cost before your latest bill.** On first setup, hours before your latest billing period are estimates based on that bill.

## Troubleshooting

Turn on debug logging under the integration's menu (**⋮ → Enable debug logging**), reproduce the problem, then open an [issue](https://github.com/berniemur/ha-dominion-energy/issues) with the log. Remove your account number and anything personal first.

## Credits

Built on [`dompower`](https://pypi.org/project/dompower/), which does the work of talking to Dominion's service.

## License

MIT. See [LICENSE](https://github.com/berniemur/ha-dominion-energy/blob/main/LICENSE).
