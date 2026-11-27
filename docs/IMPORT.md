# Import gói game (frontend + math) và chạy nội bộ

## 1. Lệnh nhanh

```bash
python -m slotmath run examples/lucky_fruits
```

Mở http://127.0.0.1:8000 để chơi bằng frontend riêng của gói. Các sản phẩm khác
của gói (các khu vực pháp lý khác) nằm ở `/play/<product_id>/`.

`run` nhận một **thư mục** hoặc một **file `.zip`**. Lệnh này import gói, tính
lại math chính xác, kiểm tra RTP mà gói khai báo và kiểm tra tuân thủ. Nếu có
mục FAIL, lệnh **từ chối chạy**. Ví demo được bật sẵn (tự nạp 100.00); thêm
`--no-demo` để tắt.

Chỉ import mà không chạy:

```bash
python -m slotmath import-package my_game.zip
```

## 2. Cấu trúc gói

```
my_game/
  slotgame.json
  math/          game.json  |  reels.csv + paytable.csv + paylines.csv + rules.json  |  par.xlsx
  frontend/      index.html + assets (bản build tĩnh của bạn; không có thì dùng UI dựng sẵn)
```

`slotgame.json`:

```json
{
  "id": "my_game",
  "name": "My Game",
  "math": "math",
  "frontend": "frontend",
  "expected_rtp": 0.9642,
  "rtp_tolerance": 0.0001,
  "products": [
    {"jurisdiction": "UKGC", "line_bets": [1, 2, 5, 10, 25], "rng": "system"},
    {"jurisdiction": "CW_CGA", "line_bets": [1, 5, 10, 50], "rng": "provably_fair"}
  ]
}
```

* **`expected_rtp`**: RTP mà team math khai báo, ví dụ lấy từ PAR sheet của họ.
  Engine tính RTP chính xác bằng cách duyệt hết mọi tổ hợp. Nếu kết quả lệch
  quá `rtp_tolerance`, **import thất bại** và không có file nào được ghi. Đây
  là bước kiểm tra chéo giữa file math và con số mà team math đưa ra.
* **`products`**: mỗi mục là một khu vực pháp lý. Mức cược nào vượt giới hạn
  của khu vực sẽ tự bị loại. Autoplay, turbo và thời gian tối thiểu mỗi vòng
  lấy theo quy định chặt hơn (giữa khu vực và cấu hình của bạn).
* Kết quả import gồm `games/<id>.json`, `docs/PAR_<id>.md`,
  `products/<id>_<khu vực>.json` và `packages/<id>/frontend/`.

## 3. Math dạng CSV / Excel

| Bảng | Định dạng |
|---|---|
| `reels.csv` / sheet `Reels` | Mỗi cột là một reel (tiêu đề `Reel1..ReelN`). Các strip có thể dài ngắn khác nhau; ô trống ở cuối được bỏ qua. |
| `paytable.csv` / sheet `Paytable` | Cột đầu là `symbol`, các cột sau là số symbol liên tiếp (`3,4,5`). Giá trị là hệ số × line bet; ô trống là không trả. |
| `paylines.csv` / sheet `Paylines` | Mỗi dòng là một line, mỗi cột là một reel, giá trị là chỉ số hàng (0 = hàng trên cùng). |
| `rules.json` / sheet `Rules` (`key \| value`) | `name, rows, wild, scatter, scatter_pays, free_spins_awards, free_spins_multiplier, free_spins_retrigger, max_win_x`. Trong Excel, các map viết dạng `3:2, 4:10, 5:50`. |
| `free_reels.csv` / sheet `FreeReels` | Tuỳ chọn: reel strip riêng cho free spins. |

CSV dùng được dấu phân cách `,`, `;` hoặc tab.

Chuyển đổi qua lại giữa các định dạng (chuyển xong vẫn giữ nguyên fingerprint):

```bash
python -m slotmath export-math games/classic_5x3.json out.xlsx --format xlsx
```

```bash
python -m slotmath analyze math/par.xlsx
```

## 4. Nối frontend của bạn: SDK `/sdk/slotmath.js`

Frontend nào cũng dùng được (HTML thuần, React, Vite, Pixi, Phaser…), miễn là
build ra file tĩnh. Thêm SDK vào trang:

```html
<script src="/sdk/slotmath.js"></script>
```

```js
const game = await SlotMath.connect({ playerId: "p1" });
// game.game     : reels, rows, strips, paylines, paytable, rtp, max_win_x (từ file math)
// game.settings : line_bets, min_round_ms, autoplay, turbo, no_ldw_celebration,
//                 display_net_position, display_session_time (theo khu vực pháp lý)

const round = await game.spin(game.lineBets[0]);   // server quyết định kết quả
// round.base.window[row][reel], round.base.line_wins[{line, symbol, count, win, positions}]
// round.free_spins[...], round.win, round.max_win_reached
// ... chạy animation ...
await game.finish(round);   // chờ đủ min_round_ms, ack, cập nhật số dư

game.shouldCelebrate(round) // false với "thua trá hình thắng" (win ≤ cược) nếu khu vực cấm
game.formatMoney(minor)     // định dạng tiền theo currency
game.unfinishedRound        // ván chưa hiển thị xong -> phát lại rồi gọi finish()
await game.history(20)      // xem lại ván cũ
await game.rotateSeed()     // provably fair: công bố seed cũ, tạo commitment mới
await game.verifyAll()      // {ok, bad, pending, problems}: xác minh ngay trong trình duyệt
game.onChange(fn)           // lắng nghe số dư / thống kê thay đổi
```

Ví dụ đầy đủ ở `examples/lucky_fruits/frontend/game.js` (khoảng 150 dòng).

**Quy tắc cho frontend riêng:**
- Tuyệt đối không tự tính kết quả; chỉ hiển thị `round` mà server trả về.
- Luôn gọi `finish(round)` khi hiển thị xong ván.
- Tôn trọng `settings`: ẩn autoplay/turbo nếu không được phép, hiển thị lãi/lỗ
  và đồng hồ phiên nếu khu vực yêu cầu.

**Đường dẫn asset:**
- Với `slotmath run`, frontend được phục vụ ở `/`, nên đường dẫn tuyệt đối
  (`/assets/...`) vẫn chạy.
- Ở `/play/<id>/` thì cần build với base tương đối, ví dụ Vite:
  `base: './'`.
- Route kiểu SPA (đường dẫn không có đuôi file) sẽ trả về `index.html`.

## 5. Bảo mật khi import

- File zip bị từ chối nếu có đường dẫn thoát ra ngoài (`../`), symlink, hoặc
  quá lớn (hơn 5.000 file hoặc hơn 200MB).
- Đường dẫn `math` và `frontend` trong manifest phải nằm trong gói.
- Frontend chỉ được phục vụ dạng file tĩnh; server không chạy code nào của gói.
