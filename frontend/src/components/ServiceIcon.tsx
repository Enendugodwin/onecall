import { DropletIcon, PlugIcon, SnowflakeIcon, TruckIcon, WrenchIcon } from "./icons";

export function ServiceIcon({ serviceType, className = "" }: { serviceType: string; className?: string }) {
  const common = { className: `h-5 w-5 ${className}` };
  switch (serviceType) {
    case "mechanic":
      return <WrenchIcon {...common} />;
    case "towing":
      return <TruckIcon {...common} />;
    case "electrician":
      return <PlugIcon {...common} />;
    case "plumber":
      return <DropletIcon {...common} />;
    default:
      return <SnowflakeIcon {...common} />;
  }
}
