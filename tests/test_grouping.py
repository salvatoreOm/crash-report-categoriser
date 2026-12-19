"""Which reports belong together, shown on apps other than the sample's."""

from tests.helpers import TrackerTestCase, trace

A = "io.harbour.delivery"


class SameRelease(TrackerTestCase):
    def test_line_numbers_and_values_do_not_matter(self):
        self.assertTogether(
            trace("java.lang.IllegalStateException: Order 81f2 is already closed", f"{A}.orders.OrderStore.close(OrderStore.kt:10)"),
            trace("java.lang.IllegalStateException: Order 77 is already closed", f"{A}.orders.OrderStore.close(OrderStore.kt:99)"),
        )

    def test_words_that_vary_without_digits(self):
        self.assertTogether(*(
            trace(f"java.lang.IllegalStateException: No rate card {name} for region {region}", f"{A}.pricing.RateCards.find(RateCards.kt:8)")
            for name, region in [("gold", "north"), ("night-owl", "south"), ("weekend", "east")]
        ))

    def test_different_functions(self):
        self.assertApart(
            trace("java.lang.NullPointerException", f"{A}.orders.OrderEditor.save(OrderEditor.kt:5)"),
            trace("java.lang.NullPointerException", f"{A}.maps.RouteMerger.merge(RouteMerger.kt:5)"),
        )

    def test_different_errors_in_one_function(self):
        self.assertApart(
            trace("java.lang.SecurityException: Needs permission", f"{A}.alarms.Alarms.schedule(Alarms.kt:54)"),
            trace("java.lang.IllegalArgumentException: Required value was null.", f"{A}.alarms.Alarms.schedule(Alarms.kt:52)"),
        )

    def test_different_messages_from_one_function(self):
        self.assertApart(
            trace("java.lang.IllegalStateException: Cart has no address", f"{A}.cart.Checkout.submit(Checkout.kt:40)"),
            trace("java.lang.IllegalStateException: Payment method expired", f"{A}.cart.Checkout.submit(Checkout.kt:52)"),
        )

    def test_different_null_members_in_one_function(self):
        npe = "java.lang.NullPointerException: Attempt to invoke virtual method 'java.lang.String {}' on a null object reference"
        self.assertApart(
            trace(npe.format(f"{A}.model.Courier.getName()"), f"{A}.orders.OrderRow.bind(OrderRow.kt:40)"),
            trace(npe.format(f"{A}.model.Address.getStreet()"), f"{A}.orders.OrderRow.bind(OrderRow.kt:44)"),
        )

    def test_shared_helper_is_not_blamed(self):
        for helper in ("ui.BaseActivity.requireArgs(BaseActivity.kt:9)", "util.Money.parse(Money.kt:9)", "net.RestClient.send(RestClient.kt:9)"):
            with self.subTest(helper=helper):
                self.assertApart(
                    trace("java.lang.IllegalStateException: bad state", f"{A}.{helper}", f"{A}.orders.OrdersActivity.onCreate(OrdersActivity.kt:20)"),
                    trace("java.lang.IllegalStateException: bad state", f"{A}.{helper}", f"{A}.chat.ChatActivity.onCreate(ChatActivity.kt:31)"),
                )

    def test_generated_dao_called_from_two_places(self):
        locked = "android.database.sqlite.SQLiteDatabaseLockedException: database is locked (code 5 SQLITE_BUSY)"
        self.assertTogether(
            trace(locked, f"{A}.db.TripDao_Impl.insert(TripDao_Impl.java:9)", f"{A}.db.TripStore.save(TripStore.kt:30)", f"{A}.trips.TripScreen.onStop(TripScreen.kt:3)"),
            trace(locked, f"{A}.db.TripDao_Impl.update(TripDao_Impl.java:7)", f"{A}.db.TripStore.save(TripStore.kt:33)", f"{A}.sync.Uploader.upload(Uploader.kt:3)"),
        )

    def test_wrapped_and_bare_error(self):
        bare = trace("java.lang.IllegalArgumentException: Unknown status: LOST", f"{A}.model.Status.parse(Status.kt:20)", f"{A}.orders.OrderActivity.onCreate(OrderActivity.kt:41)")
        wrapped = trace(f"java.lang.RuntimeException: Unable to start activity ComponentInfo{{{A}/{A}.orders.OrderActivity}}", cause=bare)
        self.assertTogether(bare, wrapped)

    def test_same_wrapper_around_different_errors(self):
        outer = lambda cause: trace("java.lang.RuntimeException: Upload failed", f"{A}.sync.Uploader.run(Uploader.kt:9)", cause=cause)  # noqa: E731
        self.assertApart(
            outer(trace("java.lang.NullPointerException", f"{A}.sync.Packer.pack(Packer.kt:4)")),
            outer(trace("java.lang.ArithmeticException: divide by zero", f"{A}.sync.Batcher.size(Batcher.kt:7)")),
        )

    def test_trace_cut_before_the_deepest_cause(self):
        deepest = "java.net.SocketException: Socket closed\n\tat java.net.SocketInputStream.read(SocketInputStream.java:1)\n\t... 3 more"
        error, frame = "java.io.IOException: unexpected end of stream", f"{A}.feed.FeedApi.fetch(FeedApi.kt:5)"
        self.assertTogether(trace(error, frame), trace(error, frame, cause=deepest))

    def test_out_of_memory_at_different_allocations(self):
        oom = "java.lang.OutOfMemoryError: Failed to allocate a {} byte allocation with {} free bytes"
        path = (f"{A}.photo.PhotoLoader.decode(PhotoLoader.kt:50)", f"{A}.photo.PhotoCache.get(PhotoCache.kt:8)")
        self.assertTogether(
            trace(oom.format(5000, 10), *path),
            trace(oom.format(700, 22), f"{A}.photo.PhotoLoader.resize(PhotoLoader.kt:70)", *path),
            trace(oom.format(900, 31), f"{A}.photo.PhotoLoader.read(PhotoLoader.kt:90)", *path),
        )

    def test_recursion_overflowing_at_either_function(self):
        walk, visit = f"{A}.menu.Tree.walk(Tree.kt:5)", f"{A}.menu.Tree.visit(Tree.kt:9)"
        self.assertTogether(
            trace("java.lang.StackOverflowError: stack size 8192KB", *[walk, visit] * 20),
            trace("java.lang.StackOverflowError: stack size 1024KB", *[visit, walk] * 20),
        )

    def test_unknown_sdk_is_not_taken_for_the_app(self):
        sdk = "net.adsrus.sdk.AdLoader.load(AdLoader.java:5)"
        self.assertApart(
            trace("java.lang.IllegalStateException: not ready", sdk, f"{A}.home.HomeScreen.show(HomeScreen.kt:5)"),
            trace("java.lang.IllegalStateException: not ready", sdk, f"{A}.offers.OfferScreen.show(OfferScreen.kt:5)"),
        )

    def test_no_app_code_on_the_stack(self):
        json = "com.squareup.moshi.JsonDataException: Expected a string but was NULL at path $.orders[{}].{}"
        frame = "com.squareup.moshi.JsonUtf8Reader.nextString(JsonUtf8Reader.java:{})"
        first, again, other = self.group(
            trace(json.format(1, "eta"), frame.format(10)),
            trace(json.format(42, "eta"), frame.format(12)),
            trace(json.format(1, "price"), frame.format(10)),
        )
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)

    def test_list_crash_is_told_apart_by_adapter(self):
        text = "java.lang.IndexOutOfBoundsException: Inconsistency detected. Invalid view holder adapter positionViewHolder{{{} position={}}}, adapter:{}@{}"
        frame = "androidx.recyclerview.widget.RecyclerView$Recycler.validate(RecyclerView.java:6)"
        first, again, other = self.group(
            trace(text.format("abcdef", 3, f"{A}.orders.OrderAdapter", "1f"), frame),
            trace(text.format("12ab9", 8, f"{A}.orders.OrderAdapter", "fe"), frame),
            trace(text.format("9b1", 8, f"{A}.chat.ChatAdapter", "a0"), frame),
        )
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)


class AcrossReleases(TrackerTestCase):
    """Each change must link in a new release and must not link in the same one."""

    OLD = trace("java.lang.IllegalStateException: Cart 5 was already paid", f"{A}.cart.CartStore.pay(CartStore.kt:7)", f"{A}.cart.CartModel$onPay$1.invokeSuspend(CartModel.kt:20)")
    CHANGES = {
        "class and function renamed": trace("java.lang.IllegalStateException: Cart 8 was already paid", f"{A}.cart.CartRepository.settle(CartRepository.kt:9)", f"{A}.cart.CartModel$onPay$2.invokeSuspend(CartModel.kt:25)"),
        "package moved": trace("java.lang.IllegalStateException: Cart 8 was already paid", f"{A}.checkout.data.CartStore.pay(CartStore.kt:9)", f"{A}.checkout.CartModel$onPay$2.invokeSuspend(CartModel.kt:25)"),
        "throwing line extracted": trace("java.lang.IllegalStateException: Cart 8 was already paid", f"{A}.cart.CartStore.ensureUnpaid(CartStore.kt:30)", f"{A}.cart.CartStore.pay(CartStore.kt:9)", f"{A}.cart.CartModel$onPay$1.invokeSuspend(CartModel.kt:25)"),
    }

    def test_change_at_a_release_boundary(self):
        for name, new in self.CHANGES.items():
            with self.subTest(name):
                self.assertTogether(self.OLD, new, releases=["2.0.0", "2.1.0"])

    def test_look_alikes_in_the_same_release(self):
        for name in ("class and function renamed", "throwing line extracted"):
            with self.subTest(name):
                self.assertApart(self.OLD, self.CHANGES[name], releases=["2.0.0", "2.0.0"])
                self.open_fresh()

    def open_fresh(self):
        self.store.close()
        self.store.delete(self.db_path)
        self.open()

    def test_whole_class_renamed(self):
        npe = "java.lang.NullPointerException: Attempt to read from field 'int Trip.eta' on a null object reference"
        self.assertTogether(
            trace(npe, f"{A}.trips.TripAdapter.bindEta(TripAdapter.kt:7)", f"{A}.trips.TripAdapter.onBindViewHolder(TripAdapter.kt:3)"),
            trace(npe, f"{A}.trips.TripListAdapter.bindEta(TripListAdapter.kt:7)", f"{A}.trips.TripListAdapter.onBindViewHolder(TripListAdapter.kt:3)"),
            releases=["2.0.0", "2.1.0"],
        )

    def test_error_reported_differently(self):
        frames = (f"{A}.sync.Merger.merge(Merger.kt:9)", f"{A}.sync.Job.doWork(Job.kt:3)")
        old, new = trace("java.lang.NullPointerException", *frames), trace("java.lang.IllegalArgumentException: Required value was null.", *frames)
        self.assertTogether(old, new, releases=["2.0.0", "2.1.0"])
        self.open_fresh()
        self.assertApart(old, new, releases=["2.0.0", "2.0.0"])

    def test_unrelated_bug_introduced_as_another_is_fixed(self):
        font = "android.content.res.Resources$NotFoundException: Font resource ID #0x7f09000{} could not be retrieved."
        self.assertApart(
            trace(font.format(1), f"{A}.theme.Typography.load(Typography.kt:3)", f"{A}.MainActivity.onCreate(MainActivity.kt:3)"),
            trace(font.format(2), f"{A}.receipt.ReceiptPdf.fonts(ReceiptPdf.kt:3)", f"{A}.receipt.ReceiptPdf.export(ReceiptPdf.kt:9)"),
            releases=["2.0.0", "2.1.0"],
        )

    def test_old_release_still_reporting_next_week(self):
        """People update slowly: the old form keeps arriving beside the new one."""
        self.group(self.OLD, releases=["2.0.0"])
        new = self.CHANGES["class and function renamed"]
        self.assertEqual(set(self.group(new, self.OLD, releases=["2.1.0", "2.0.0"])), {1})
