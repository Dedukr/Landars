"use client";
import React from "react";
import { useTranslations } from "next-intl";
import Image from "next/image";

interface ProductImageCollageProps {
  images: string[];
  alt: string;
  className?: string;
  layout?: "grid" | "masonry";
  onImageClick?: (index: number) => void;
}

const ProductImageCollage: React.FC<ProductImageCollageProps> = ({
  images,
  alt,
  className = "",
  onImageClick,
}) => {
  const t = useTranslations("productCard");
  // Filter out null/undefined images
  const validImages = images.filter((img) => img && img.trim() !== "");

  const handleImageClick = (index: number) => {
    onImageClick?.(index);
  };

  // If no images, show placeholder
  if (validImages.length === 0) {
    return (
      <div
        className={`aspect-square rounded-lg flex items-center justify-center ${className}`}
        style={{ background: "var(--sidebar-bg)" }}
      >
        <span className="text-6xl" style={{ color: "var(--muted-foreground)" }}>
          🍎
        </span>
      </div>
    );
  }

  // Single image - full display
  if (validImages.length === 1) {
    return (
      <div
        className={`relative aspect-square rounded-lg overflow-hidden ${className}`}
        style={{
          background: "var(--card-bg)",
          border: "1px solid var(--sidebar-border)",
        }}
        onClick={() => handleImageClick(0)}
        onKeyDown={(e) => e.key === "Enter" && handleImageClick(0)}
        role={onImageClick ? "button" : undefined}
        tabIndex={onImageClick ? 0 : undefined}
      >
        <Image
          src={validImages[0]}
          alt={alt}
          fill
          className="object-cover"
          priority
        />
      </div>
    );
  }

  // Two images - side by side
  if (validImages.length === 2) {
    return (
      <div className={`grid grid-cols-2 gap-2 ${className}`}>
        {validImages.map((image, index) => (
          <div
            key={index}
            className="relative aspect-square rounded-lg overflow-hidden cursor-pointer group"
            style={{
              background: "var(--card-bg)",
              border: "1px solid var(--sidebar-border)",
            }}
            onClick={() => handleImageClick(index)}
          >
            <Image
              src={image}
              alt={t("imageAlt", { name: alt, number: String(index + 1) })}
              fill
              className="object-cover group-hover:scale-105 transition-transform duration-300"
            />
            <div className="absolute inset-0 bg-black/0 group-hover:bg-black/10 transition-colors duration-300" />
          </div>
        ))}
      </div>
    );
  }

  // Three images - one large, two small
  if (validImages.length === 3) {
    return (
      <div className={`grid grid-cols-2 gap-2 ${className}`}>
        <div
          className="relative row-span-2 rounded-lg overflow-hidden cursor-pointer group"
          style={{
            background: "var(--card-bg)",
            border: "1px solid var(--sidebar-border)",
          }}
          onClick={() => handleImageClick(0)}
        >
          <Image
            src={validImages[0]}
            alt={t("imageAlt", { name: alt, number: "1" })}
            fill
            className="object-cover group-hover:scale-105 transition-transform duration-300"
          />
          <div className="absolute inset-0 bg-black/0 group-hover:bg-black/10 transition-colors duration-300" />
        </div>
        <div
          className="relative aspect-square rounded-lg overflow-hidden cursor-pointer group"
          style={{
            background: "var(--card-bg)",
            border: "1px solid var(--sidebar-border)",
          }}
          onClick={() => handleImageClick(1)}
        >
          <Image
            src={validImages[1]}
            alt={t("imageAlt", { name: alt, number: "2" })}
            fill
            className="object-cover group-hover:scale-105 transition-transform duration-300"
          />
          <div className="absolute inset-0 bg-black/0 group-hover:bg-black/10 transition-colors duration-300" />
        </div>
        <div
          className="relative aspect-square rounded-lg overflow-hidden cursor-pointer group"
          style={{
            background: "var(--card-bg)",
            border: "1px solid var(--sidebar-border)",
          }}
          onClick={() => handleImageClick(2)}
        >
          <Image
            src={validImages[2]}
            alt={t("imageAlt", { name: alt, number: "3" })}
            fill
            className="object-cover group-hover:scale-105 transition-transform duration-300"
          />
          <div className="absolute inset-0 bg-black/0 group-hover:bg-black/10 transition-colors duration-300" />
        </div>
      </div>
    );
  }

  // Four or more images - grid layout
  if (validImages.length === 4) {
    return (
      <div className={`grid grid-cols-2 gap-2 ${className}`}>
        {validImages.map((image, index) => (
          <div
            key={index}
            className="relative aspect-square rounded-lg overflow-hidden cursor-pointer group"
            style={{
              background: "var(--card-bg)",
              border: "1px solid var(--sidebar-border)",
            }}
            onClick={() => handleImageClick(index)}
          >
            <Image
              src={image}
              alt={t("imageAlt", { name: alt, number: String(index + 1) })}
              fill
              className="object-cover group-hover:scale-105 transition-transform duration-300"
            />
            <div className="absolute inset-0 bg-black/0 group-hover:bg-black/10 transition-colors duration-300" />
          </div>
        ))}
      </div>
    );
  }

  // Five or more images - first large, rest grid
  return (
    <>
      <div className={`grid grid-cols-3 gap-2 ${className}`}>
        {/* Main large image */}
        <div
          className="relative col-span-2 row-span-2 rounded-lg overflow-hidden cursor-pointer group"
          style={{
            background: "var(--card-bg)",
            border: "1px solid var(--sidebar-border)",
          }}
          onClick={() => handleImageClick(0)}
        >
          <Image
            src={validImages[0]}
            alt={t("imageAlt", { name: alt, number: "1" })}
            fill
            className="object-cover group-hover:scale-105 transition-transform duration-300"
          />
          <div className="absolute inset-0 bg-black/0 group-hover:bg-black/10 transition-colors duration-300" />
        </div>

        {/* Smaller images */}
        {validImages.slice(1, 5).map((image, index) => (
          <div
            key={index + 1}
            className="relative aspect-square rounded-lg overflow-hidden cursor-pointer group"
            style={{
              background: "var(--card-bg)",
              border: "1px solid var(--sidebar-border)",
            }}
            onClick={() => handleImageClick(index + 1)}
          >
            <Image
              src={image}
              alt={t("imageAlt", { name: alt, number: String(index + 2) })}
              fill
              className="object-cover group-hover:scale-105 transition-transform duration-300"
            />
            <div className="absolute inset-0 bg-black/0 group-hover:bg-black/10 transition-colors duration-300" />
            {/* Show "+X more" overlay if this is the last visible image */}
            {index === 3 && validImages.length > 5 && (
              <div className="absolute inset-0 bg-black/50 flex items-center justify-center">
                <span className="text-white font-semibold text-sm">
                  {t("morePhotos", { count: validImages.length - 5 })}
                </span>
              </div>
            )}
          </div>
        ))}
      </div>
    </>
  );
};

export default ProductImageCollage;

