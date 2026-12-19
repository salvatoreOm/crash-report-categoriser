"""Knowledge about Android/JVM code in general. Nothing here names a specific app."""

import re

# Code that ships with the platform or comes from well-known libraries.
LIBRARY_PREFIXES = tuple(
    """
    android. androidx. java. javax. jdk. sun. libcore. dalvik. kotlin. kotlinx. com.android.
    com.google. com.facebook. com.squareup. com.bumptech. com.airbnb. com.jakewharton.
    com.fasterxml. com.amazonaws. com.microsoft. com.appsflyer. com.adjust. com.mixpanel.
    com.amplitude. com.segment. com.braze. com.onesignal. com.stripe. com.revenuecat.
    com.samsung. com.huawei. com.miui. com.xiaomi. com.oppo. com.vivo. com.oneplus. miui.
    org.json. org.xml. org.w3c. org.apache. org.chromium. org.jetbrains. org.koin.
    org.greenrobot. org.intellij. org.bouncycastle. org.conscrypt. org.slf4j. org.joda.
    org.threeten. org.junit. org.webrtc. org.sqlite. net.sqlcipher. net.zetetic.
    okhttp3. okio. retrofit2. dagger. hilt_aggregated_deps. rx. io.reactivex. io.ktor.
    io.grpc. io.realm. io.sentry. io.netty. io.coil. io.objectbox. io.flutter. io.insert-koin.
    coil. coil3. timber. leakcanary. bolts. butterknife. app.cash. arrow. moe.banana.
    com.sun. org.kodein. com.tencent. com.unity3d. _COROUTINE.
    """.split()
)

# Plumbing that many features call. When it throws, the mistake is normally in
# the caller, so it is skipped when looking for the code to blame.
HELPER_PACKAGES = {
    "util", "utils", "utility", "utilities", "common", "base", "ext", "exts", "extension",
    "extensions", "helper", "helpers", "net", "network", "networking", "http", "json",
    "serialization", "serializer", "serializers", "parsing", "converter", "converters",
}
HELPER_CLASS = re.compile(
    r"^(Base[A-Z]\w*|Abstract[A-Z]\w*"
    r"|\w*(Utils?|Extensions?|ExtensionsKt|Ext|ExtKt|UtilsKt|Exception|Error"
    r"|Preconditions|Assertions?|JsonAdapter|TypeAdapter|TypeConverters?|Serializer|Deserializer"
    r"|HttpClient|ApiClient|RestClient|Interceptor|Delegates?)"
    r"|Args|Bundles|Cursors|Dates|Files|Json|Numbers|Strings|Uris|Views)$"
)
# Output of annotation processors: Room, Moshi, Hilt, Dagger, view binding.
GENERATED_CLASS = re.compile(r"(_Impl|_Factory|_MembersInjector|JsonAdapter|\$serializer|Binding)$|^(Hilt_|Dagger)")

# Methods whose name says only "the framework called this screen".
LIFECYCLE_METHOD = re.compile(
    r"^(on[A-Z]\w*|run|call|invoke|doWork|execute|get|set|apply|accept|handle|load|init|start|stop|<init>|<clinit>)$"
)

# The failing line is just whichever allocation came last, not the mistake.
RESOURCE_ERRORS = {"OutOfMemoryError"}
RECURSION_ERRORS = {"StackOverflowError"}

# Ways of reporting the same kind of mistake. A release that swaps `!!` for
# `requireNotNull` changes the exception type but not the bug.
NULL_ERRORS = {"NullPointerException", "KotlinNullPointerException", "UninitializedPropertyAccessException"}
RANGE_ERRORS = {
    "IndexOutOfBoundsException", "ArrayIndexOutOfBoundsException",
    "StringIndexOutOfBoundsException", "NoSuchElementException",
}
PARSE_ERRORS = {
    "NumberFormatException", "ParseException", "DateTimeParseException", "JSONException",
    "JsonDataException", "JsonEncodingException", "JsonParseException", "JsonSyntaxException",
    "SerializationException",
}
CAST_ERRORS = {"ClassCastException", "TypeCastException"}
FAMILIES = {"null": NULL_ERRORS, "range": RANGE_ERRORS, "parse": PARSE_ERRORS, "cast": CAST_ERRORS}
NULL_MESSAGE = re.compile(r"\bnull\b", re.I)

# The runtime writes these messages and rewords them between Android versions,
# so different wording is not evidence of a different issue.
RUNTIME_WORDED = NULL_ERRORS | RANGE_ERRORS | CAST_ERRORS | RESOURCE_ERRORS | RECURSION_ERRORS | {
    "ArithmeticException", "NegativeArraySizeException", "ConcurrentModificationException",
}


def is_library(class_name: str) -> bool:
    return class_name.startswith(LIBRARY_PREFIXES) or "." not in class_name


def simple_name(type_name: str) -> str:
    return re.split(r"[.$]", type_name)[-1]


def family(type_name: str, message: str) -> str:
    """Name the kind of mistake behind an exception, or "" if unknown."""
    name = simple_name(type_name)
    for label, members in FAMILIES.items():
        if name in members:
            return label
    if name in ("IllegalArgumentException", "IllegalStateException") and NULL_MESSAGE.search(message):
        return "null"
    return ""
