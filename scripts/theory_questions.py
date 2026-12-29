"""Curated networking theory questions; first option in each row is correct."""
import random
from seed_db import DEFAULT_DATABASE, import_questions

DATA = {
    ("TCP Socket", "easy"): [
        ("TCP cung cấp dạng dữ liệu nào cho ứng dụng?", "Luồng byte có thứ tự", "Các datagram độc lập", "Các khung Ethernet", "Các bản ghi DNS"),
        ("Trong mô hình client-server TCP, client thường dùng hàm nào để chủ động kết nối?", "connect()", "listen()", "accept()", "bind()"),
        ("Sau khi socket server được bind, hàm nào đưa socket vào trạng thái chờ kết nối?", "listen()", "recv()", "send()", "getaddrinfo()"),
        ("TCP hoạt động ở tầng nào trong mô hình TCP/IP?", "Tầng giao vận", "Tầng liên kết", "Tầng ứng dụng", "Tầng vật lý"),
    ],
    ("TCP Socket", "medium"): [
        ("Vì sao ứng dụng TCP cần tự quy định ranh giới thông điệp?", "TCP cung cấp luồng byte và không giữ ranh giới các lần gửi", "TCP chỉ gửi được văn bản", "TCP không hỗ trợ truyền nhiều byte", "TCP luôn tự thêm ký tự xuống dòng"),
        ("Một lệnh send() trên socket TCP có thể trả về giá trị nhỏ hơn độ dài yêu cầu vì sao?", "Chỉ một phần dữ liệu được chấp nhận để gửi", "TCP chỉ hỗ trợ một byte", "Đầu nhận đã xác nhận mọi byte", "Socket tự chuyển thành UDP"),
        ("Trong TCP, điều khiển luồng chủ yếu giúp tránh tình huống nào?", "Bên gửi làm tràn khả năng nhận của bên nhận", "Tên miền không phân giải được", "Địa chỉ MAC bị trùng", "Ứng dụng gửi sai định dạng JSON"),
        ("Khi recv() trên socket TCP trả về 0 sau khi peer đóng phần gửi bình thường, điều đó thường báo hiệu gì?", "Không còn dữ liệu vì peer đã đóng chiều gửi", "Dữ liệu luôn đang đến", "Socket đã chuyển sang UDP", "Server vừa đổi địa chỉ IP"),
    ],
    ("TCP Socket", "hard"): [
        ("Trong TCP, ACK tích lũy thường biểu thị điều gì?", "Số thứ tự byte tiếp theo mà bên nhận mong đợi", "Số cổng của bên nhận", "Tổng số kết nối đồng thời", "Số lần ứng dụng gọi recv()"),
        ("Mục đích chính của trạng thái TIME-WAIT trong TCP là gì?", "Cho phép xử lý các segment cũ và hoàn tất đóng kết nối tin cậy", "Bắt buộc mã hóa mọi kết nối", "Phân giải tên miền trước khi đóng", "Giữ cửa sổ nhận luôn bằng không"),
        ("Khi dùng nonblocking connect() và nhận EINPROGRESS trên POSIX, bước kiểm tra phù hợp sau khi socket sẵn sàng ghi là gì?", "Kiểm tra SO_ERROR bằng getsockopt()", "Giả định kết nối chắc chắn thành công", "Gọi listen() để hoàn tất bắt tay", "Đọc TTL của bản ghi DNS"),
        ("Trong TCP, cờ SYN và FIN ảnh hưởng thế nào đến không gian sequence?", "Mỗi cờ tiêu thụ một số sequence", "Không cờ nào tiêu thụ sequence", "Chỉ FIN tiêu thụ port", "Chúng đặt lại sequence của mọi kết nối"),
    ],
    ("UDP", "easy"): [
        ("UDP cung cấp kiểu truyền nào?", "Datagram giữ ranh giới bản tin", "Luồng byte không ranh giới", "Truy cập bộ nhớ dùng chung", "Chuyển mạch kênh"),
        ("Header UDP chứa cặp thông tin nào để phân biệt ứng dụng gửi và nhận?", "Cổng nguồn và cổng đích", "Tên miền nguồn và mật khẩu", "Địa chỉ MAC và URL", "Sequence và ACK của TCP"),
        ("UDP có bắt buộc thực hiện bắt tay ba bước trước khi gửi không?", "Không", "Có, giống TCP", "Chỉ khi dùng IPv4", "Chỉ khi dùng DNS"),
        ("UDP header cơ bản có độ dài bao nhiêu?", "8 byte", "4 byte", "20 byte", "40 byte"),
    ],
    ("UDP", "medium"): [
        ("Khi datagram UDP bị mất, UDP tự thực hiện thao tác nào?", "Không tự truyền lại datagram đó", "Luôn truyền lại đến khi được xác nhận", "Tự chuyển sang TCP", "Tự sửa nội dung tại bên nhận"),
        ("Nếu ứng dụng cần phát hiện datagram UDP bị đảo thứ tự, nên bổ sung gì trong giao thức ứng dụng?", "Số thứ tự bản tin", "Chỉ đổi port đích", "Chỉ đổi tên miền", "Cờ SYN của TCP"),
        ("Khi một datagram UDP quá lớn bị phân mảnh IP và một mảnh bị mất, kết quả thường là gì?", "Không thể tái lắp toàn bộ datagram", "Ứng dụng luôn nhận toàn bộ datagram", "UDP tự yêu cầu gửi lại mảnh bị mất", "Router chuyển datagram thành luồng TCP"),
        ("Trường UDP Length bao gồm những phần nào?", "Header UDP và dữ liệu UDP", "Chỉ dữ liệu ứng dụng", "Chỉ header IP", "Header Ethernet và toàn bộ khung"),
    ],
    ("UDP", "hard"): [
        ("Gọi connect() trên UDP socket thường có ý nghĩa nào?", "Đặt peer mặc định mà không tạo bắt tay tin cậy", "Thực hiện TCP three-way handshake", "Biến UDP thành giao thức hướng kết nối tin cậy", "Tự triển khai truyền lại mọi datagram"),
        ("Checksum UDP sử dụng pseudo-header IP nhằm hỗ trợ phát hiện vấn đề nào?", "Giao nhầm endpoint và hỏng dữ liệu", "Đánh cắp mật khẩu người dùng", "Tắc nghẽn trên mọi router", "Lỗi phân giải tên miền"),
        ("Ứng dụng truyền lưu lượng lớn qua UDP trên Internet nên xử lý tắc nghẽn thế nào?", "Áp dụng điều khiển tốc độ hoặc tắc nghẽn phù hợp", "Luôn gửi tối đa vì UDP tự điều khiển tắc nghẽn", "Bỏ qua vì mạng IP bảo đảm không tắc nghẽn", "Chỉ tăng kích thước datagram"),
        ("Khi ứng dụng nhận UDP bằng bộ đệm nhỏ hơn datagram đến, điều gì cần lưu ý?", "Datagram có thể bị cắt và phần dư không trở thành bản tin kế tiếp", "Phần dư luôn xuất hiện như datagram tiếp theo", "UDP tự chuyển dữ liệu còn lại sang TCP", "Bộ đệm tự tăng vô hạn"),
    ],
    ("DNS", "easy"): [
        ("Bản ghi DNS nào thường ánh xạ tên máy sang địa chỉ IPv4?", "A", "AAAA", "MX", "NS"),
        ("Bản ghi DNS nào thường ánh xạ tên máy sang địa chỉ IPv6?", "AAAA", "A", "MX", "PTR"),
        ("Bản ghi DNS nào chỉ định máy chủ nhận thư cho một miền?", "MX", "A", "PTR", "SOA serial"),
        ("Bản ghi NS dùng để chỉ định điều gì?", "Máy chủ tên có thẩm quyền cho miền hoặc vùng", "Số cổng của web server", "Mật khẩu quản trị DNS", "Địa chỉ MAC của router"),
    ],
    ("DNS", "medium"): [
        ("Resolver đệ quy thường làm gì khi chưa có câu trả lời trong cache?", "Truy vấn các máy chủ DNS cần thiết thay mặt client", "Tự tạo địa chỉ IP ngẫu nhiên", "Chỉ hỏi lại ứng dụng client", "Gửi gói ARP ra Internet"),
        ("Bản ghi CNAME thường biểu thị điều gì?", "Một tên bí danh trỏ đến tên chuẩn khác", "Một địa chỉ IPv4", "Một số cổng TCP", "Một khóa mã hóa Wi-Fi"),
        ("DNS TTL giúp resolver quyết định điều gì?", "Thời gian tối đa thông thường dữ liệu có thể lưu trong cache", "Số lần bắt tay TCP", "Kích thước địa chỉ IPv6", "Số người dùng đồng thời"),
        ("Máy chủ DNS authoritative có vai trò chính nào?", "Cung cấp dữ liệu có thẩm quyền cho zone mà nó phục vụ", "Cấp phát địa chỉ IP qua DHCP", "Mã hóa mọi kết nối HTTP", "Định tuyến gói tin bằng BGP"),
    ],
    ("DNS", "hard"): [
        ("DNSSEC chủ yếu cung cấp thuộc tính nào cho dữ liệu DNS?", "Xác thực nguồn gốc và toàn vẹn dữ liệu", "Bí mật nội dung của mọi truy vấn", "Ẩn toàn bộ địa chỉ IP của client", "Thay thế hoàn toàn TLS"),
        ("Khi phản hồi DNS qua UDP có cờ TC báo bị cắt, resolver thường có thể làm gì?", "Thử lại truy vấn bằng TCP", "Giả định phần bị thiếu là không tồn tại", "Đổi sang ARP", "Tự tạo bản ghi A"),
        ("Phản hồi NXDOMAIN thể hiện điều gì?", "Tên miền được truy vấn không tồn tại theo phản hồi", "Tên tồn tại nhưng chắc chắn không có bản ghi A", "Máy chủ đã xác thực mật khẩu", "Truy vấn đã dùng TCP"),
        ("Trong DNS, phản hồi NODATA khác NXDOMAIN ở điểm nào?", "Tên có thể tồn tại nhưng không có bản ghi thuộc loại được hỏi", "NODATA luôn có nghĩa tên không tồn tại", "NXDOMAIN nghĩa là truy vấn thành công và có dữ liệu", "Hai thuật ngữ luôn đồng nghĩa"),
    ],
}

DATA[("TCP Socket", "easy")] += [
    ("Socket TCP server thường dùng hàm nào để nhận kết nối mới?", "accept()", "sendto()", "gethostname()", "select()"),
    ("Hàm bind() thường gắn socket với thông tin nào?", "Địa chỉ cục bộ và cổng", "Tên người dùng và mật khẩu", "Địa chỉ MAC của mọi client", "Bản ghi DNS MX"),
    ("Trên POSIX, đối số SOCK_STREAM của socket() thường chọn kiểu giao tiếp nào?", "Luồng byte", "Datagram", "Khung Ethernet thô", "Bản ghi DNS"),
    ("Quá trình thiết lập kết nối TCP thông thường bắt đầu bằng cờ nào?", "SYN", "FIN", "RST", "PSH"),
    ("Địa chỉ cổng TCP dùng để phân biệt điều gì trên một máy?", "Điểm cuối của các dịch vụ giao vận", "Tên tệp trên đĩa", "Độ dài địa chỉ MAC", "Mức pin của thiết bị"),
    ("TCP có hỗ trợ truyền dữ liệu đồng thời hai chiều trên một kết nối không?", "Có, hỗ trợ song công", "Không, chỉ một chiều", "Chỉ khi dùng UDP", "Chỉ khi không có địa chỉ IP"),
    ("Thành phần nào thường khởi tạo kết nối TCP trong mô hình client-server?", "Client", "DNS root server", "Switch Ethernet", "Ổ đĩa server"),
    ("Hàm nào thường dùng để nhận dữ liệu từ socket TCP đã kết nối?", "recv()", "listen()", "bind()", "getaddrinfo()"),
]
DATA[("TCP Socket", "medium")] += [
    ("Lệnh accept() thành công thường trả về gì?", "Socket mới đại diện kết nối được chấp nhận", "Chính socket lắng nghe duy nhất cho mọi kết nối", "Địa chỉ DNS gốc", "Tổng số byte đã gửi"),
    ("Socket lắng nghe sau khi accept() thành công thường có thể làm gì?", "Tiếp tục chấp nhận kết nối khác", "Chỉ dùng để đọc dữ liệu client vừa kết nối", "Tự chuyển thành UDP", "Không bao giờ nhận thêm kết nối"),
    ("ACK trong TCP hỗ trợ cơ chế nào?", "Xác nhận dữ liệu đã nhận", "Mã hóa mật khẩu", "Phân giải tên miền", "Cấp phát IP động"),
    ("Tại sao một lần recv() có thể chứa dữ liệu từ nhiều lần send() của peer?", "TCP không giữ ranh giới các lần gọi send", "Mỗi send tạo chính xác một bản tin ở bên nhận", "UDP tự nối các socket", "IP bảo đảm một gói cho mỗi lệnh send"),
    ("Trên socket TCP blocking, recv() thường làm gì khi chưa có dữ liệu và kết nối vẫn mở?", "Chờ dữ liệu hoặc sự kiện kết thúc/lỗi", "Luôn trả ngay 0", "Tự gửi FIN", "Đổi địa chỉ cục bộ"),
    ("Điều khiển tắc nghẽn TCP có mục đích chính gì?", "Giảm áp lực của bên gửi lên mạng bị tắc nghẽn", "Mã hóa dữ liệu ứng dụng", "Cấp địa chỉ IP", "Thay thế cổng nguồn"),
    ("Vì sao socket server có thể cần xử lý nhiều client song song?", "Các client có thể cùng kết nối và gửi yêu cầu", "Mỗi máy chỉ có thể có một địa chỉ IP", "TCP không cho phép nhiều kết nối", "DNS chỉ phục vụ một truy vấn"),
    ("Hàm shutdown(socket, SHUT_WR) trên socket TCP thường tác động gì?", "Đóng chiều gửi trong khi chiều nhận có thể tiếp tục", "Luôn đóng toàn bộ tiến trình", "Đổi socket sang trạng thái lắng nghe", "Xóa mọi bản ghi DNS"),
]
DATA[("TCP Socket", "hard")] += [
    ("Cửa sổ nhận được quảng bá trong TCP liên quan chủ yếu đến điều gì?", "Khả năng nhận dữ liệu của bên nhận", "Số lượng tên miền trong cache", "Độ dài mật khẩu TLS", "Kích thước khung hình màn hình"),
    ("Trong TCP, dữ liệu đến sai thứ tự thường được ứng xử ra sao?", "Có thể được đệm chờ phần còn thiếu tùy triển khai", "Bắt buộc đưa ngay cho ứng dụng sai thứ tự", "Luôn chuyển sang UDP", "Tự đổi thành địa chỉ DNS"),
    ("TCP retransmission timeout có liên hệ trực tiếp với điều gì?", "Thời điểm cần thử truyền lại dữ liệu chưa được xác nhận", "Thời gian tồn tại cache DNS", "Độ dài tên miền", "Thời gian cấp địa chỉ DHCP"),
    ("Giá trị backlog truyền cho listen() liên quan đến điều gì?", "Hàng đợi kết nối đang chờ được chấp nhận", "Số byte tối đa trong mỗi recv()", "Số bản ghi MX", "Độ dài header UDP"),
    ("Khi nonblocking recv() báo EAGAIN hoặc EWOULDBLOCK, thường nên hiểu thế nào?", "Hiện chưa có dữ liệu sẵn sàng để đọc", "Peer chắc chắn đã đóng bình thường", "Dữ liệu đã được mã hóa", "DNS không tìm thấy tên"),
    ("TCP sequence number đánh số chủ yếu theo đơn vị nào?", "Byte trong luồng dữ liệu", "Lần gọi hàm của ứng dụng", "Tên miền", "Socket lắng nghe"),
    ("Khi mạng phân mảnh hoặc gộp dữ liệu, ứng dụng TCP nên thiết kế bộ phân tích message thế nào?", "Đệm byte và chỉ xử lý khi đã đủ message theo giao thức", "Giả định mỗi recv trả đúng một message", "Bỏ qua dữ liệu đến từng phần", "Tạo socket mới cho mỗi byte"),
    ("TCP RST thường biểu thị điều gì trong ngữ cảnh một kết nối?", "Yêu cầu đặt lại hoặc từ chối kết nối", "Xác nhận bản ghi DNS", "Bắt đầu truyền UDP multicast", "Cam kết ứng dụng đã xử lý dữ liệu"),
]
DATA[("UDP", "easy")] += [
    ("UDP là giao thức thuộc tầng nào?", "Giao vận", "Vật lý", "Liên kết dữ liệu", "Trình bày"),
    ("UDP có tự bảo đảm các datagram đến đúng thứ tự gửi không?", "Không", "Luôn bảo đảm", "Chỉ với cổng 53", "Chỉ khi dữ liệu là văn bản"),
    ("Phương thức POSIX nào thường nhận datagram UDP cùng địa chỉ bên gửi?", "recvfrom()", "accept()", "listen()", "fork()"),
    ("Trường nào sau đây nằm trong UDP header?", "Checksum", "Sequence number", "Cờ SYN", "Window size của TCP"),
    ("Đặc điểm nào làm UDP phù hợp với nhiều ứng dụng thời gian thực?", "Ứng dụng có thể ưu tiên độ trễ và tự xử lý mất gói", "UDP luôn bảo đảm mọi gói đến đủ", "UDP bắt buộc mã hóa dữ liệu", "UDP tự tạo kết nối TCP"),
    ("Một UDP datagram có thể chứa dữ liệu ứng dụng không?", "Có", "Không bao giờ", "Chỉ khi dùng TCP", "Chỉ khi không có cổng đích"),
    ("UDP thường được mô tả là giao thức như thế nào?", "Không kết nối", "Luôn hướng kết nối bằng bắt tay", "Chỉ chạy trên Ethernet", "Chỉ dùng cho email"),
    ("Tổng số trường cơ bản trong header UDP là bao nhiêu?", "4", "2", "6", "12"),
]
DATA[("UDP", "medium")] += [
    ("Nếu ứng dụng cần giao hàng tin cậy khi dùng UDP, ai cần bổ sung cơ chế tương ứng?", "Ứng dụng hoặc giao thức tầng trên", "UDP tự làm mặc định", "Chỉ card màn hình", "Máy chủ DNS gốc"),
    ("Giá trị cổng đích trong UDP giúp máy nhận làm gì?", "Chuyển datagram đến endpoint phù hợp", "Tính tuổi của bản ghi DNS", "Xác định kích thước màn hình", "Cấp địa chỉ IP nguồn"),
    ("Ứng dụng UDP có thể gặp hiện tượng datagram bị nhân bản không?", "Có, ứng dụng cần xử lý nếu điều đó quan trọng", "Không, UDP bảo đảm loại bỏ mọi bản sao", "Chỉ TCP mới truyền được dữ liệu", "Không nếu dùng cổng lớn hơn 1024"),
    ("Điều gì phân biệt UDP datagram với TCP byte stream ở giao diện ứng dụng?", "UDP giữ ranh giới từng datagram", "UDP luôn nối các lần gửi thành luồng liên tục", "TCP giữ chính xác ranh giới từng send", "TCP không thể nhận nhiều byte"),
    ("Trong UDP, cổng nguồn có thể giúp bên nhận điều gì?", "Xác định cổng để phản hồi phía gửi", "Xác định mật khẩu ứng dụng", "Chứng minh danh tính mật mã", "Xác định TTL DNS"),
    ("UDP checksum không nhằm cung cấp thuộc tính nào?", "Xác thực mật mã danh tính người gửi", "Phát hiện một số lỗi dữ liệu", "Kiểm tra các trường giao vận", "Hỗ trợ phát hiện giao nhầm endpoint"),
    ("Vì sao các ứng dụng dùng UDP có thể cần đặt timeout?", "Datagram hoặc phản hồi có thể bị mất", "UDP luôn phản hồi ngay", "Timeout giúp TCP bắt tay", "DNS không có bộ nhớ cache"),
    ("Ứng dụng UDP có thể gửi đến nhiều người nhận bằng cơ chế mạng nào nếu được hỗ trợ?", "Multicast", "TCP accept", "DNS CNAME", "TLS handshake"),
]
DATA[("UDP", "hard")] += [
    ("Pseudo-header được dùng trong tính UDP checksum có được truyền như một phần UDP header không?", "Không", "Có, luôn nằm trong 8 byte header", "Chỉ có trong ứng dụng", "Nó chính là DNS record"),
    ("Một ứng dụng UDP gửi với tốc độ vượt khả năng đường truyền kéo dài có thể gây gì?", "Mất gói và tắc nghẽn", "Bảo đảm độ trễ giảm", "Tự bật điều khiển tắc nghẽn TCP", "Loại bỏ nhu cầu đệm"),
    ("Khi UDP được kết nối bằng connect(), send() thường dùng địa chỉ nào?", "Peer mặc định đã thiết lập trên socket", "Mọi địa chỉ IP cùng lúc", "DNS root bất kỳ", "Địa chỉ MAC do ứng dụng đoán"),
    ("Trong IPv4, trường UDP checksum bằng 0 có ý nghĩa truyền thống nào?", "Checksum không được tạo", "Datagram được xác thực mật mã", "Payload chắc chắn rỗng", "Đã có TCP ACK"),
    ("Kích thước datagram quá lớn so với MTU đường đi có thể gây vấn đề gì?", "Phân mảnh hoặc bị loại tùy giao thức và cấu hình", "Luôn được chuyển nguyên vẹn mà không hạn chế", "Biến dữ liệu thành DNS query", "Làm UDP tự mã hóa"),
    ("UDP có mặc định cung cấp cơ chế chống phát lại bản tin không?", "Không; giao thức ứng dụng cần bổ sung nếu cần", "Có, nhờ cờ SYN", "Có, nhờ trường UDP Length", "Chỉ cần đổi port nguồn là đủ"),
    ("Ứng dụng UDP dùng số thứ tự và bộ đệm có thể xử lý điều gì?", "Phát hiện mất gói và sắp xếp lại bản tin", "Thay thế hoàn toàn IP", "Bảo đảm bí mật dữ liệu", "Tăng kích thước địa chỉ MAC"),
    ("Tại sao ứng dụng UDP cần giới hạn tần suất truyền lại?", "Để tránh làm tình trạng tắc nghẽn trở nên xấu hơn", "Vì UDP tự cấm mọi gói lặp", "Vì DNS TTL luôn bằng không", "Để mở rộng header IPv4"),
]
DATA[("DNS", "easy")] += [
    ("Tên miền đầy đủ kết thúc bằng dấu chấm biểu thị điều gì?", "Tên tuyệt đối tính từ DNS root", "Tên bắt buộc thuộc mạng nội bộ", "Một địa chỉ IPv4", "Một số cổng"),
    ("DNS root nằm ở đâu trong cấu trúc tên miền?", "Ở đỉnh của cây phân cấp DNS", "Bên dưới mọi tên máy", "Trong header UDP", "Trong tệp của từng ứng dụng"),
    ("DNS thường được sử dụng để làm gì?", "Tra cứu dữ liệu gắn với tên miền", "Cấp phát RAM", "Thay thế card mạng", "Biên dịch mã nguồn"),
    ("Tên miền gồm các phần ngăn cách thường bằng ký tự nào?", "Dấu chấm", "Dấu gạch chéo ngược", "Dấu phần trăm", "Dấu bằng"),
    ("Cổng dịch vụ DNS truyền thống là cổng nào?", "53", "25", "80", "443"),
    ("Loại bản ghi nào thường liên quan đến tên bí danh DNS?", "CNAME", "MX", "SOA", "AAAA"),
    ("Ứng dụng thường nhờ thành phần nào tra cứu tên miền?", "Resolver", "Trình biên dịch", "Bộ cấp nguồn", "Bộ điều khiển màn hình"),
    ("DNS là hệ thống tên có cấu trúc nào?", "Phân cấp và phân tán", "Chỉ lưu trong một tệp trên từng client", "Chỉ gồm địa chỉ MAC", "Không có khái niệm miền"),
]
DATA[("DNS", "medium")] += [
    ("Bản ghi PTR thường được dùng trong loại tra cứu nào?", "Tra cứu ngược địa chỉ sang tên", "Tìm cổng UDP khả dụng", "Tạo kết nối TCP", "Đặt mật khẩu tài khoản"),
    ("Một DNS zone là gì?", "Phần không gian tên được quản trị dưới thẩm quyền nhất định", "Một gói TCP đang truyền", "Một cổng vật lý trên router", "Một loại socket UDP"),
    ("Máy chủ DNS authoritative khác resolver cache ở điểm nào?", "Nó phục vụ dữ liệu có thẩm quyền cho zone của mình", "Nó chỉ có thể lưu cache", "Nó không thể trả bản ghi", "Nó luôn là client TCP"),
    ("Bản ghi SOA chứa thông tin gì về zone?", "Thông tin quản trị và thông số liên quan đến zone", "Chỉ địa chỉ MAC của client", "Mật khẩu người dùng", "Chỉ cổng TCP của máy chủ web"),
    ("Truy vấn DNS loại AAAA yêu cầu dạng dữ liệu gì?", "Địa chỉ IPv6 gắn với tên", "Địa chỉ IPv4 gắn với tên", "Máy chủ thư", "Tên bí danh bất kỳ"),
    ("DNS có thể dùng TCP trong trường hợp nào?", "Khi cần, chẳng hạn sau phản hồi UDP bị cắt", "Không bao giờ", "Chỉ để cấp phát DHCP", "Chỉ cho địa chỉ MAC"),
    ("Bản ghi MX chứa ưu tiên để hỗ trợ việc gì?", "Lựa chọn thứ tự ưu tiên máy chủ thư", "Chọn kích thước datagram UDP", "Đặt TTL cho TCP", "Xác thực mật khẩu"),
    ("Vì sao thay đổi DNS có thể chưa xuất hiện ngay với mọi client?", "Một số resolver vẫn giữ dữ liệu cũ trong cache", "TCP không hỗ trợ địa chỉ IP", "DNS tự xóa mọi bản ghi mới", "Mỗi client bắt buộc khởi động lại router gốc"),
]
DATA[("DNS", "hard")] += [
    ("DNS delegation dùng bản ghi nào ở zone cha để chỉ máy chủ có thẩm quyền cho zone con?", "NS", "A duy nhất", "MX", "TXT duy nhất"),
    ("Glue record trong DNS delegation thường giúp giải quyết tình huống nào?", "Cung cấp địa chỉ nameserver khi cần phá vòng phụ thuộc tên", "Mã hóa nội dung zone", "Thay thế mọi bản ghi NS", "Đặt TCP sequence"),
    ("CNAME tại một owner name thông thường có thể cùng tồn tại với bản ghi dữ liệu A tại cùng tên đó không?", "Không, theo quy tắc CNAME thông thường", "Luôn bắt buộc có A tại cùng tên", "Chỉ khi dùng UDP", "Chỉ khi TTL lớn hơn 60"),
    ("Negative caching trong DNS liên quan đến việc lưu loại kết quả nào?", "Kết quả phủ định như NXDOMAIN hoặc NODATA", "Chỉ bản ghi A thành công", "Mật khẩu DNS", "Các segment TCP bị mất"),
    ("DNSSEC có tự mã hóa nội dung truy vấn giữa client và resolver không?", "Không; DNSSEC chủ yếu xác thực dữ liệu DNS", "Có, mọi truy vấn đều bí mật", "Có, bằng UDP checksum", "Có, bằng bản ghi MX"),
    ("Trong DNS zone, SOA serial có ích cho việc gì?", "Nhận biết thay đổi phiên bản zone giữa các máy chủ", "Xác định cổng nguồn UDP", "Đánh số TCP ACK", "Xác định mật khẩu resolver"),
    ("DNS over TLS chủ yếu bảo vệ đoạn liên lạc nào?", "Kết nối DNS giữa client và DNS server hỗ trợ TLS", "Tự bảo đảm mọi dữ liệu zone đều được DNSSEC ký", "Toàn bộ đường đi mọi gói IP", "Mọi tệp trong máy client"),
    ("DNS response code SERVFAIL thường có nghĩa gì?", "Máy chủ không thể hoàn thành xử lý truy vấn", "Tên chắc chắn không tồn tại", "Dữ liệu DNSSEC chắc chắn hợp lệ", "Ứng dụng đã đăng nhập thành công"),
]

# Các câu bổ sung được viết riêng; đáp án đúng đứng đầu mỗi hàng.
EXTRA = {
 ("TCP Socket", "easy"): [
  ("Hàm socket() dùng để làm gì?", "Tạo một endpoint giao tiếp", "Chấm điểm bài thi", "Phân giải bản ghi MX", "Mã hóa đĩa"),
  ("Địa chỉ IP trong kết nối socket dùng để nhận diện điều gì?", "Máy hoặc giao diện mạng", "Phương án trả lời", "Mật khẩu của client", "Phiên bản DNS zone"),
  ("Trong client-server, server thường làm gì trước khi client kết nối?", "Lắng nghe tại một địa chỉ và cổng", "Gọi recv trên mọi địa chỉ", "Tắt giao diện mạng", "Xóa bảng DNS"),
  ("Hàm nào thường gửi dữ liệu qua socket TCP đã kết nối?", "send()", "listen()", "bind()", "accept()"),
  ("TCP có xác nhận dữ liệu đã nhận ở tầng giao vận không?", "Có", "Không bao giờ", "Chỉ với DNS", "Chỉ với broadcast"),
  ("IP và TCP có vai trò nào tương ứng?", "IP định tuyến gói; TCP cung cấp dịch vụ giao vận", "IP hiển thị giao diện; TCP lưu mật khẩu", "IP cấp dữ liệu DNS; TCP định dạng đĩa", "Cả hai chỉ dùng cho email"),
  ("Thư viện socket thường biểu diễn cổng mạng bằng loại giá trị nào?", "Số nguyên", "Đường dẫn tệp", "Ảnh bitmap", "Tên người dùng"),
  ("Sau khi thiết lập kết nối TCP, dữ liệu có thể đi theo hướng nào?", "Cả hai hướng", "Chỉ từ server sang client", "Chỉ từ client sang server", "Không có hướng nào"),
 ],
 ("TCP Socket", "medium"): [
  ("Vì sao cần vòng lặp nhận khi giao thức TCP dùng header độ dài cố định?", "Một recv có thể trả ít byte hơn độ dài header", "recv luôn trả toàn bộ message", "TCP không truyền được header", "Header là bản ghi MX"),
  ("Giao thức ứng dụng có thể phân định message trên TCP bằng cách nào?", "Dùng trường độ dài hoặc ký tự phân cách", "Dựa chắc chắn vào từng recv", "Dựa vào tên hàm bind", "Chỉ dựa vào cổng nguồn"),
  ("Socket lắng nghe và socket do accept trả về có vai trò gì?", "Một socket nhận kết nối mới, socket kia giao tiếp với client", "Cả hai chỉ lưu bản ghi DNS", "Cả hai đều không nhận dữ liệu", "Chúng luôn là cùng một descriptor"),
  ("Trong TCP, nhận dữ liệu đầy đủ ở tầng giao vận có đồng nghĩa ứng dụng đã lưu vào database không?", "Không, đó là hai mức xác nhận khác nhau", "Có, TCP tự commit database", "Có, nhưng chỉ với UDP", "Không vì TCP không xác nhận byte"),
  ("Vì sao cần kiểm tra giá trị trả về của send()?", "Để biết lỗi hoặc số byte thực sự được chấp nhận", "Để biết bản ghi DNS MX", "Để đổi socket thành UDP", "Vì send luôn gửi đúng một byte"),
  ("Tại sao server cần đóng socket sau khi sử dụng xong?", "Giải phóng tài nguyên hệ thống", "Để tạo địa chỉ MAC mới", "Để thay thế DNS", "Để tăng kích thước TCP header"),
  ("Nếu nhiều client gửi đến cùng cổng server TCP, server phân biệt kết nối chủ yếu bằng gì?", "Các endpoint địa chỉ và cổng của kết nối", "Chỉ bằng nội dung ký tự đầu tiên", "Chỉ bằng địa chỉ MAC server", "Chỉ bằng tên tệp log"),
  ("Trong thiết kế socket, timeout giúp ứng dụng tránh điều gì?", "Chờ vô hạn khi peer không phản hồi", "Phải dùng địa chỉ IP", "Phải kiểm tra giá trị lỗi", "Truyền dữ liệu hai chiều"),
 ],
 ("TCP Socket", "hard"): [
  ("Nếu một TCP ACK xác nhận dữ liệu, điều gì chưa chắc đã xảy ra?", "Ứng dụng bên nhận đã xử lý dữ liệu", "TCP bên nhận đã nhận dữ liệu được xác nhận", "ACK mang số xác nhận", "Hai endpoint dùng IP"),
  ("TCP zero window thông báo tình huống nào?", "Bên nhận hiện không quảng bá không gian nhận bổ sung", "Tên miền không tồn tại", "Socket không có địa chỉ IP", "Ứng dụng đã xác thực"),
  ("SACK trong TCP giúp bên gửi biết thêm điều gì?", "Các khoảng dữ liệu đã nhận ngoài ACK tích lũy", "Mật khẩu kết nối", "Tên miền của mọi router", "Địa chỉ MAC của ứng dụng"),
  ("Trên socket TCP, MSG_PEEK trong recv thường dùng để làm gì?", "Xem dữ liệu sẵn có mà chưa lấy khỏi hàng đợi nhận", "Đóng chiều gửi", "Đặt lại kết nối", "Phân mảnh IP"),
  ("Mục tiêu của TCP window scaling là gì?", "Hỗ trợ cửa sổ nhận hiệu dụng lớn hơn giới hạn trường cơ bản", "Mã hóa số sequence", "Thay thế địa chỉ IP", "Giảm header UDP"),
  ("TCP MSS mô tả giới hạn nào?", "Lượng dữ liệu TCP tối đa trong một segment theo thỏa thuận", "Số lượng socket tối đa của hệ điều hành", "Độ dài tối đa DNS zone", "Số gói IP tối đa trên Internet"),
  ("Tại sao không nên đọc message TCP bằng đúng một recv duy nhất?", "Dữ liệu có thể đến từng phần hoặc gộp", "recv luôn trả dữ liệu đã sắp xếp sai", "TCP chỉ gửi được UDP", "recv là hàm phân giải tên"),
  ("Tác động của Nagle algorithm liên quan chủ yếu tới điều gì?", "Hạn chế gửi quá nhiều segment nhỏ", "Đổi địa chỉ DNS", "Chặn mọi xác nhận TCP", "Mã hóa HTTP"),
 ],
 ("UDP", "easy"): [
  ("Trong UDP, dữ liệu ứng dụng được đóng gói thành đơn vị gì?", "Datagram", "Bản ghi DNS", "Tệp trên đĩa", "Tên miền"),
  ("UDP dùng cổng đích để làm gì?", "Xác định endpoint nhận trên máy đích", "Đặt mật khẩu", "Tạo tên miền", "Chọn card đồ họa"),
  ("UDP có dùng cờ SYN như TCP để bắt tay không?", "Không", "Có trong mọi datagram", "Chỉ với DNS", "Chỉ với IPv6"),
  ("UDP header chứa thông tin nào về chiều dài?", "Độ dài datagram UDP", "Độ dài mật khẩu", "Chiều dài đường cáp", "Số lượng router"),
  ("Ứng dụng có thể gửi datagram UDP mà chưa nhận được phản hồi trước đó không?", "Có", "Không bao giờ", "Chỉ khi TCP hoàn tất", "Chỉ khi không có dữ liệu"),
  ("UDP chạy cùng với giao thức mạng nào để truyền qua Internet?", "IP", "SQL", "HTML", "USB filesystem"),
  ("Trường UDP source port mô tả điều gì?", "Cổng phía gửi", "Cổng phía nhận", "Độ dài datagram", "Phiên bản DNS"),
  ("UDP có bắt buộc mọi ứng dụng dùng cùng một cổng không?", "Không", "Có, luôn cổng 80", "Có, luôn cổng 53", "Có, luôn cổng 443"),
 ],
 ("UDP", "medium"): [
  ("Nếu UDP gửi hai datagram, bên nhận có chắc nhận đủ cả hai không?", "Không, một hoặc cả hai có thể mất", "Có, UDP tự xác nhận", "Có, nếu dùng văn bản", "Có, nếu cổng nguồn là số chẵn"),
  ("Vì sao ứng dụng UDP cần kiểm tra độ dài dữ liệu nhận?", "Để xử lý datagram đúng định dạng và tránh đọc vượt dữ liệu", "Vì UDP không có header", "Vì mỗi datagram luôn dài bằng nhau", "Để tạo TCP ACK"),
  ("Dùng UDP cho trò chơi thời gian thực có thể hữu ích khi nào?", "Khi dữ liệu mới có thể quan trọng hơn việc chờ gói cũ", "Khi cần UDP tự bảo đảm mọi gói", "Khi không có mạng IP", "Khi cần UDP tự mã hóa"),
  ("UDP có tự điều chỉnh thứ tự datagram theo thời gian gửi không?", "Không", "Luôn luôn", "Chỉ với địa chỉ IPv4", "Chỉ với cổng nguồn khác không"),
  ("Máy nhận dùng cặp nào để phân phối một datagram UDP đến socket phù hợp?", "Thông tin địa chỉ và cổng liên quan", "Tên tệp client", "Tên người dùng hệ điều hành", "Độ phân giải màn hình"),
  ("UDP checksum chủ yếu được dùng để làm gì?", "Phát hiện một số lỗi truyền dữ liệu", "Giữ bí mật nội dung", "Tự truyền lại datagram", "Đặt thời gian hết hạn cache"),
  ("UDP có thể được dùng với IPv6 không?", "Có", "Không", "Chỉ khi chuyển thành TCP", "Chỉ khi không có payload"),
  ("Đối với UDP, gói đến lặp lại có thể ảnh hưởng gì đến ứng dụng?", "Tác vụ có thể bị xử lý nhiều lần nếu không có chống trùng", "UDP tự bảo đảm chỉ xử lý một lần", "Luôn làm tăng TTL DNS", "Luôn đóng socket"),
 ],
 ("UDP", "hard"): [
  ("Vì sao dữ liệu gửi UDP nên vừa với giới hạn đường đi khi có thể?", "Giảm rủi ro phân mảnh và mất toàn bộ datagram", "Để UDP tự có ACK", "Để không cần địa chỉ IP", "Để thay DNS resolver"),
  ("Khi thiết kế giao thức yêu cầu-phản hồi trên UDP, request ID giúp gì?", "Ghép phản hồi với yêu cầu tương ứng", "Tự mã hóa payload", "Tự tránh mọi tắc nghẽn", "Thay cổng đích"),
  ("UDP checksum có bảo vệ địa chỉ IP trong tính toán qua pseudo-header không?", "Có, pseudo-header bao gồm địa chỉ IP nguồn và đích", "Không, checksum chỉ tính cổng nguồn", "Chỉ bảo vệ tên miền", "Chỉ bảo vệ địa chỉ MAC"),
  ("Ứng dụng UDP sử dụng ACK riêng nhưng không giới hạn số lần gửi lại có rủi ro gì?", "Tăng lưu lượng khi mạng đang mất gói", "Tự biến thành TCP chuẩn", "Tự giải quyết tắc nghẽn", "Không bao giờ hết bộ nhớ"),
  ("Một UDP datagram chứa dữ liệu rỗng có nhất thiết bất hợp lệ không?", "Không, payload UDP có thể rỗng", "Có, payload phải chứa ít nhất một byte", "Có, trừ khi dùng TCP", "Có, vì UDP không có header"),
  ("Nếu cần bảo mật nội dung ứng dụng gửi qua UDP, lựa chọn nào có thể phù hợp?", "Dùng giao thức bảo mật tầng trên được thiết kế cho datagram", "Chỉ dựa vào UDP checksum", "Chỉ đổi cổng nguồn", "Chỉ giảm kích thước datagram"),
  ("UDP checksum có đảm bảo phát hiện mọi lỗi dữ liệu có thể xảy ra không?", "Không, checksum có thể không phát hiện một số lỗi", "Có, mọi lỗi đều được phát hiện tuyệt đối", "Có, đồng thời xác thực danh tính", "Có, nếu TTL lớn hơn không"),
  ("Trong một giao thức trên UDP, thông tin timeout và retry nên được thiết kế dựa trên điều gì?", "Yêu cầu ứng dụng và điều kiện mạng", "Chỉ tên file chương trình", "Màu giao diện ứng dụng", "Chiều dài tên người dùng"),
 ],
 ("DNS", "easy"): [
  ("Bản ghi A lưu loại địa chỉ nào?", "IPv4", "IPv6", "MAC", "Cổng TCP"),
  ("Trong tên www.example.com, phần com thường là gì?", "Tên miền cấp cao nhất", "Địa chỉ IPv4", "Số cổng", "Tên tệp"),
  ("DNS server có thể trả nhiều địa chỉ cho một tên không?", "Có", "Không bao giờ", "Chỉ nếu không dùng IP", "Chỉ với cổng 25"),
  ("Ứng dụng tra cứu DNS thường bắt đầu từ thông tin gì?", "Tên và loại dữ liệu cần hỏi", "Mật khẩu database", "Màu giao diện", "Số thứ tự TCP"),
  ("DNS thường phục vụ ở tầng nào?", "Ứng dụng", "Vật lý", "Nguồn điện", "Bộ nhớ cache CPU"),
  ("Tên miền giúp người dùng điều gì?", "Dùng tên dễ nhớ để tham chiếu tài nguyên", "Tránh hoàn toàn sử dụng địa chỉ mạng", "Tăng kích thước RAM", "Thay hệ điều hành"),
  ("DNS resolver có thể lưu câu trả lời tạm thời không?", "Có", "Không bao giờ", "Chỉ trong header TCP", "Chỉ trên card màn hình"),
  ("Máy chủ DNS nào giữ dữ liệu có thẩm quyền cho zone của nó?", "Authoritative server", "Trình biên dịch", "TCP client", "Switch Ethernet"),
 ],
 ("DNS", "medium"): [
  ("Một RRset trong DNS thường gồm các bản ghi chung những yếu tố nào?", "Cùng tên, lớp và loại", "Chỉ cùng mật khẩu", "Cùng cổng nguồn", "Cùng địa chỉ MAC"),
  ("Bản ghi TXT có thể dùng để làm gì?", "Lưu dữ liệu văn bản theo quy ước ứng dụng", "Thay thế tất cả địa chỉ IP", "Thiết lập TCP window", "Đặt địa chỉ MAC"),
  ("Trong DNS, truy vấn iterative thường có thể nhận được gì thay vì đáp án cuối cùng?", "Thông tin giới thiệu đến máy chủ khác", "Mật khẩu người dùng", "Dữ liệu từ ổ cứng client", "Socket TCP đã kết nối"),
  ("Vì sao DNS cache làm giảm số truy vấn lên máy chủ authoritative?", "Resolver có thể dùng câu trả lời còn hiệu lực đã lưu", "Cache thay đổi tên miền thành địa chỉ MAC", "Authoritative server không cần dữ liệu", "Cache vô hiệu hóa IP"),
  ("Khi tên miền có nhiều bản ghi A, các bản ghi đó thuộc loại nào?", "Các địa chỉ IPv4 gắn với tên đó", "Các mật khẩu của tên miền", "Các cổng TCP của client", "Các TTL TCP"),
  ("Bản ghi SOA xuất hiện trong bối cảnh quản lý gì?", "DNS zone", "ARP cache", "TCP socket backlog", "Ổ cứng"),
  ("Loại DNS record nào liên quan trực tiếp đến máy chủ tên của một zone?", "NS", "MX", "PTR", "AAAA"),
  ("DNS query với loại MX thường để tìm gì?", "Thông tin máy chủ nhận thư của miền", "Địa chỉ MAC client", "Độ dài socket buffer", "TCP congestion window"),
 ],
 ("DNS", "hard"): [
  ("DNSSEC chain of trust liên quan đến việc nào?", "Xác minh dữ liệu qua các khóa và bản ghi ủy quyền tin cậy", "Mã hóa mọi gói UDP", "Chọn cổng nguồn cố định", "Đảm bảo HTTP luôn nhanh"),
  ("DNS amplification là nguy cơ nào?", "Phản hồi lớn hơn truy vấn có thể bị lợi dụng cùng địa chỉ nguồn giả", "DNS tự tăng RAM vật lý", "TCP tự đổi thành UDP", "Tên miền dài ra trong cache"),
  ("Trong DNS, authoritative answer được đánh dấu bởi cờ nào?", "AA", "SYN", "FIN", "PSH"),
  ("DNS transaction ID chủ yếu giúp gì?", "Ghép phản hồi với truy vấn tương ứng", "Mã hóa câu trả lời", "Tự xác thực mật khẩu", "Thay thế địa chỉ IP"),
  ("DNS over HTTPS sử dụng giao thức nào để vận chuyển truy vấn DNS?", "HTTPS", "ARP", "FTP không mã hóa", "ICMP echo"),
  ("Khi resolver có bản ghi DNS còn cache hợp lệ, nó có bắt buộc truy vấn authoritative mỗi lần không?", "Không", "Có, luôn luôn", "Chỉ khi có nhiều client", "Chỉ khi truy vấn AAAA"),
  ("DNSSEC có bảo đảm dữ liệu zone do chủ sở hữu cấu hình là chính xác về nghiệp vụ không?", "Không, nó xác minh nguồn gốc và tính toàn vẹn", "Có, mọi địa chỉ IP luôn đúng nghiệp vụ", "Có, DNSSEC tự sửa bản ghi", "Có, nhờ UDP checksum"),
  ("Zone transfer DNS giữa primary và secondary có mục đích gì?", "Đồng bộ dữ liệu zone", "Cấp địa chỉ IP cho client", "Mã hóa HTTP", "Tạo TCP sequence ngẫu nhiên"),
 ],
}
for key, rows in EXTRA.items():
    DATA[key].extend(rows)

def main():
    questions = []
    for (topic, difficulty), rows in DATA.items():
        for row in rows:
            prompt, *options = row
            correct = options[0]
            random.Random(prompt).shuffle(options)
            questions.append({"content": prompt, "topic": topic, "difficulty": difficulty,
                              "options": options, "correct_option_index": options.index(correct)})
    print(f"Added {import_questions(DEFAULT_DATABASE, questions)} of {len(questions)} curated theory questions")


if __name__ == "__main__":
    main()
