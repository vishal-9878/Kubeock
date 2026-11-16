cask "adheera" do
  arch arm: "arm64", intel: "x86_64"

  version "0.6.2"
  sha256 arm:   "33f376babcf03c60c60cae90c990b7bf11a59e1fd71e96d5ba25c7ae276b2973",
         intel: "7ea7787d37388be5bde2a188b912a5bb37652f49d46d34b7cba0e47943b55b83"

  url "https://github.com/vishal-9878/adheera/releases/download/v#{version}/adheera-#{version}-macos-#{arch}.pkg"
  name "Adheera"
  desc "Agentless desktop app for Docker, PM2 and Kubernetes on many servers, over SSH"
  homepage "https://github.com/vishal-9878/adheera"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "adheera-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: ["io.github.vishal-9878.adheera", "io.github.vishal-9878.dctl"],
            delete:  [
              "/Applications/adheera.app",
              "/usr/local/bin/adheera",
              "/usr/local/bin/adheera-ui",
              "/usr/local/lib/adheera",
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/adheera",
    "~/.config/adheera",
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
