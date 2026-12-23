#pragma once

#include "observability/CommandDiscoverySerializer.h"
#include "observability/RegistryDiscoveryPublisher.h"

using CommandDiscoveryPublisher = RegistryDiscoveryPublisher<
    kDebugCommandCount, debugCommandRegistry, serializeCommandDescriptor>;
