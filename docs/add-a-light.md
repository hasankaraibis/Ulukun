# How to add a light

This shows how to connect a lamp or LED strip to Ulukun over Wi-Fi or Bluetooth. You need Ulukun 0.7.0 or newer.

**Go to:** [Wi-Fi](#wi-fi-lights) · [Bluetooth](#bluetooth-lights) · [Say where it stands](#say-where-the-light-stands) ·
[Change or remove a light](#change-or-remove-a-light) · [If something doesn't work](#if-something-doesnt-work)

> These kinds of lights were only tested with simulated ones so far. If yours doesn't work, please
> [open an issue](https://github.com/hasankaraibis/Ulukun/issues).

## Open the search
1. Switch the light on.
2. In Ulukun, click **Add a light** at the top right.

![The "Add a light" button on the home screen](manual-open.png)

Ulukun now looks for lights on Wi-Fi, Bluetooth and USB by itself. If Windows asks whether Ulukun may use your network,
allow it for private networks. Otherwise Wi-Fi lights can't be found.

## Wi-Fi lights
**Before you start:** the light must already work in its maker's app, and be in the same home network as your PC.

| Your light | Do this first |
|---|---|
| WLED, LIFX, WiZ, Twinkly, Magic Home, Elgato | Nothing |
| Govee, Yeelight | In the maker's app, open the light's settings and switch on **LAN Control** |
| Philips Hue with a Hue Bridge | Nothing, but stay near the bridge: you will press its button |
| Nanoleaf | Nothing, but stay near the panels: you will hold their power button |

**Then:**
1. Find your light in the list.
2. Click **Add**. If the button says **Connect**, Ulukun shows you what to do next.

![The list of lights that were found](add-light.png)

### Philips Hue Bridge
1. Click **Connect** next to *Philips Hue Bridge*.
2. Press the round button on top of the bridge. Ulukun connects by itself.

   ![Ulukun waits for the button on the bridge](manual-bridge.png)
3. Switch on the lights Ulukun may use, then click **Add**. It leaves all others alone.

   ![Choosing the lights](manual-choose.png)

### Nanoleaf
Click **Connect**, then hold the power button of your panels for 5 to 7 seconds, until the small light next to it blinks.

## Bluetooth lights
**Before you start:**
- Switch on Bluetooth in Windows: Settings → Bluetooth & devices. You don't need to pair the light there.
  If it's off, Ulukun says so at the top of the window. Click **Open Bluetooth settings**, switch it on, and Ulukun
  searches again by itself.
- Close the light's app on your phone. Most of these lights talk to only one app at a time.
- Put the light in the same room as your PC.

![Ulukun says when Bluetooth is off](manual-bluetooth-off.png)

![Lights found over Bluetooth](manual-bluetooth.png)

The button next to your light shows what comes next:
- **Add:** Ulukun knows this light. Click it, and that's all.
- **Connect** next to a Hue lamp: see below.
- **Connect** next to a light of an *unknown kind*: Ulukun tries several ways to talk to it. Watch the light. If it turns red,
  then green, then blue, click **Yes, that's right**. If not, click **No, try the next one**.

> **Only connect lights that are yours.** Bluetooth goes through walls. Ulukun hides lights that are far away, because they
> are probably a neighbor's.

### Philips Hue without a bridge
1. A new lamp is ready right away. If you already use it with the Hue app, open that app on your phone and go to
   **Settings → Voice assistants → Google Home or Amazon Alexa → Make discoverable**.
2. In Ulukun, click **Connect** next to the lamp, then **Connect** again. This can take up to half a minute.

![Connecting a Hue lamp over Bluetooth](manual-pair.png)

If you have a Hue Bridge, add the bridge instead. It is much faster, which you can see with movies and games.

## Say where the light stands
Ulukun now asks where the light is, seen from the front of your monitor. In Cinema and Gaming, the light copies the part of
the picture next to it.

![Saying where each light stands](manual-place.png)

- Not sure which light is which? Click **Blink**, and that light flashes.
- Long lights also ask which way they go, for example *Bottom to top*. If the colors are upside down, choose the other way.

Click **Done**. Your light now follows Ulukun's modes and effects.

## Change or remove a light
Open **Advanced → Devices**. Every light has its own card there. You can switch it off, give it its own effect or change where
it stands. Click **⋯** to rename it, let it blink or remove it.

![The card of a light, with the menu button marked](manual-later.png)

## If something doesn't work

| Problem | Try this |
|---|---|
| The light isn't in the list | Check that it is switched on, then click **Search again** |
| A Wi-Fi light isn't found | Check that the PC and the light are in the same network. Guest Wi-Fi often keeps devices apart. |
| Govee or Yeelight isn't found | Switch on **LAN Control** in its app. Some models don't have it. |
| No Bluetooth light is found at all | Check that Bluetooth is on in Windows. Ulukun shows a notice with a button when it's off. |
| A Bluetooth light isn't found | Close its app on your phone, or switch off the phone's Bluetooth for a moment. Move the light closer. |
| A Hue lamp doesn't connect over Bluetooth | Make it discoverable in the Hue app again, then click **Connect** soon after |
| "The button wasn't pressed within a minute" | Click **Back**, then **Connect**, and press the button again |
| IKEA, Tuya / Smart Life, Tapo, Shelly, Zigbee or Matter | Connect it through [Home Assistant](https://www.home-assistant.io), a free program for smart homes |

**My light isn't in the list** at the bottom of the window shows these tips, too. There you can also enter the address of a
light or bridge yourself.

![Help for lights that were not found](manual-not-found.png)
